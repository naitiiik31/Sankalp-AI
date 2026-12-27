from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from .models import Goal, Priority, Profile, Task
from .sarvam import Voice
from .scheduler import compute_snapshot_hash, propose_recovery
from .store import Store, verified_store
from .voice import Language, Message, claim


Database = Annotated[Store, Depends(verified_store)]
router = APIRouter()

PROPOSAL_TTL_HOURS = 24


def user_today(profile: dict) -> date:
    tz_name = profile.get("timezone") or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc
    return datetime.now(tz).date()


def _normalize(text: str) -> str:
    return " ".join(text.lower().split())


def _match_by_title(query: str, items: list[dict]) -> list[dict]:
    q = _normalize(query)
    if not q:
        return []
    exact = [item for item in items if _normalize(item["title"]) == q]
    if exact:
        return exact
    contains = [item for item in items if q in _normalize(item["title"]) or _normalize(item["title"]) in q]
    if contains:
        return contains
    q_tokens = {tok for tok in q.split() if len(tok) >= 2}
    if not q_tokens:
        return []
    scored = []
    for item in items:
        t_tokens = set(_normalize(item["title"]).split())
        overlap = len(q_tokens & t_tokens)
        if overlap:
            scored.append((overlap, item))
    scored.sort(key=lambda pair: -pair[0])
    if not scored:
        return []
    top = scored[0][0]
    return [item for score, item in scored if score == top]


def _progress_summary(goals: list[dict], tasks: list[dict], today: date) -> dict:
    active_goals = sum(1 for g in goals if g.get("status") == "active")
    completed_tasks = sum(1 for t in tasks if t.get("status") == "completed")
    pending_tasks = sum(1 for t in tasks if t.get("status") == "pending")
    overdue_tasks = sum(
        1 for t in tasks
        if t.get("status") == "pending" and date.fromisoformat(str(t["scheduled_date"])) < today
    )
    today_tasks = [t for t in tasks if str(t["scheduled_date"]) == today.isoformat()]
    today_done = sum(1 for t in today_tasks if t.get("status") == "completed")
    total = completed_tasks + pending_tasks
    rate = round((completed_tasks / total) * 100) if total else None
    return {
        "active_goals": active_goals,
        "completed_tasks": completed_tasks,
        "pending_tasks": pending_tasks,
        "overdue_tasks": overdue_tasks,
        "today_done": today_done,
        "today_total": len(today_tasks),
        "completion_rate_pct": rate,
    }


def _compact_context(profile: dict, goals: list[dict], tasks: list[dict], today: date) -> dict:
    active_goals = [g for g in goals if g.get("status") == "active"][:8]
    pending = [t for t in tasks if t.get("status") == "pending"]
    overdue = [t for t in pending if date.fromisoformat(str(t["scheduled_date"])) < today]
    recent_done = [t for t in tasks if t.get("status") == "completed"][:5]
    return {
        "today": today.isoformat(),
        "name": profile.get("name"),
        "daily_minutes": profile.get("daily_minutes"),
        "rest_days": profile.get("rest_days", []),
        "active_goals": [
            {"title": g["title"], "due_date": g["due_date"], "priority": g.get("priority", "medium")}
            for g in active_goals
        ],
        "overdue_count": len(overdue),
        "pending_tasks": [
            {
                "title": t["title"],
                "date": t["scheduled_date"],
                "minutes": t["estimated_minutes"],
                "priority": t.get("priority", "medium"),
            }
            for t in pending[:15]
        ],
        "recent_completed": [t["title"] for t in recent_done],
    }


class CheckInRequest(BaseModel):
    check_in_date: date | None = None
    missed_task_ids: list[UUID] = Field(default_factory=list, max_length=50)
    reason: str = Field(default="", max_length=500)
    tomorrow_minutes: int | None = Field(default=None, ge=0, le=720)


class ProposeRequest(BaseModel):
    tomorrow_minutes: int | None = Field(default=None, ge=0, le=720)
    horizon_days: int = Field(default=14, ge=1, le=30)
    missed_task_ids: list[UUID] | None = Field(default=None, max_length=50)
    reason: str = Field(default="", max_length=500)
    check_in_id: UUID | None = None


class ActionRequest(BaseModel):
    language: Language = "Hinglish"
    messages: list[Message] = Field(min_length=1, max_length=8)


async def _create_proposal(
    db: Store,
    profile: dict,
    goals: list[dict],
    tasks: list[dict],
    today: date,
    *,
    tomorrow_minutes: int | None = None,
    horizon_days: int = 14,
    missed_task_ids: list[str] | None = None,
    reason: str = "",
    check_in_id: str | None = None,
) -> dict:
    plan = propose_recovery(
        profile,
        goals,
        tasks,
        today,
        tomorrow_minutes=tomorrow_minutes,
        horizon_days=horizon_days,
        missed_task_ids=missed_task_ids,
        reason=reason,
    )
    existing = await db.rows("schedule_proposals", select="version")
    version = max((int(p.get("version", 1)) for p in existing), default=0) + 1
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=PROPOSAL_TTL_HOURS)).isoformat()
    payload = {
        "owner": str(db.owner),
        "status": "pending",
        "version": version,
        "expires_at": expires_at,
        "reason": reason[:500],
        "check_in_id": check_in_id,
        "tomorrow_minutes": tomorrow_minutes,
        "changes": plan["changes"],
        "unscheduled": plan["unscheduled"],
        "day_capacity": plan["day_capacity"],
        "snapshot_hash": plan["snapshot_hash"],
    }
    created = await db.send("POST", "schedule_proposals", data=payload)
    return created[0]


@router.get("/check-ins")
async def list_check_ins(db: Database):
    rows = await db.rows("check_ins")
    rows.sort(key=lambda r: (str(r.get("check_in_date", "")), str(r.get("created_at", ""))), reverse=True)
    return rows


@router.post("/check-ins", status_code=201)
async def create_check_in(body: CheckInRequest, db: Database):
    profiles = await db.rows("profiles")
    profile = profiles[0] if profiles else {}
    today = user_today(profile)
    missed_ids = [str(tid) for tid in body.missed_task_ids]
    if missed_ids:
        owned_tasks = {str(t["id"]) for t in await db.rows("tasks", select="id")}
        if any(tid not in owned_tasks for tid in missed_ids):
            raise HTTPException(404, "One or more missed tasks were not found.")
    payload = {
        "owner": str(db.owner),
        "check_in_date": (body.check_in_date or today).isoformat(),
        "missed_task_ids": missed_ids,
        "reason": body.reason.strip()[:500],
        "tomorrow_minutes": body.tomorrow_minutes,
    }
    return (await db.send("POST", "check_ins", data=payload))[0]


@router.get("/schedule")
async def list_proposals(db: Database):
    rows = await db.rows("schedule_proposals")
    rows.sort(key=lambda r: str(r.get("created_at", "")), reverse=True)
    return rows


@router.get("/schedule/history")
async def list_history(db: Database):
    rows = await db.rows("schedule_history")
    rows.sort(key=lambda r: str(r.get("applied_at", "")), reverse=True)
    return rows


@router.post("/schedule/propose", status_code=201)
async def propose_schedule(body: ProposeRequest, db: Database):
    profiles = await db.rows("profiles")
    if not profiles:
        raise HTTPException(409, "Complete onboarding before generating a recovery plan.")
    profile = profiles[0]
    today = user_today(profile)
    goals = await db.rows("goals")
    tasks = await db.rows("tasks")

    check_in_id = str(body.check_in_id) if body.check_in_id else None
    if check_in_id:
        await db.one("check_ins", id=f"eq.{check_in_id}")

    missed_ids = [str(tid) for tid in body.missed_task_ids] if body.missed_task_ids is not None else None
    return await _create_proposal(
        db,
        profile,
        goals,
        tasks,
        today,
        tomorrow_minutes=body.tomorrow_minutes,
        horizon_days=body.horizon_days,
        missed_task_ids=missed_ids,
        reason=body.reason.strip(),
        check_in_id=check_in_id,
    )


@router.post("/schedule/{proposal_id}/approve")
async def approve_schedule(proposal_id: UUID, db: Database):
    proposal = await db.one("schedule_proposals", id=f"eq.{proposal_id}")
    if proposal["status"] == "approved":
        return {
            "id": str(proposal_id),
            "status": "approved",
            "already_applied": True,
            "applied_count": len(proposal.get("changes") or []),
        }
    if proposal["status"] != "pending":
        raise HTTPException(409, "This proposal is no longer pending.")

    expires_raw = str(proposal["expires_at"]).replace("Z", "+00:00")
    expires_at = datetime.fromisoformat(expires_raw)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        await db.change(
            "schedule_proposals",
            "PATCH",
            id=f"eq.{proposal_id}",
            data={"status": "expired", "decided_at": datetime.now(timezone.utc).isoformat()},
        )
        raise HTTPException(409, "This proposal has expired. Generate a fresh recovery plan.")

    profiles = await db.rows("profiles")
    if not profiles:
        raise HTTPException(409, "Complete onboarding before approving a schedule.")
    profile = profiles[0]
    goals = await db.rows("goals")
    tasks = await db.rows("tasks")
    current_hash = compute_snapshot_hash(profile, goals, tasks)
    if current_hash != proposal["snapshot_hash"]:
        raise HTTPException(409, "Your tasks or availability changed. Generate a fresh recovery plan.")

    tomorrow = user_today(profile) + timedelta(days=1)
    result = await db.send(
        "POST",
        "rpc/apply_schedule_proposal",
        data={
            "target_proposal_id": str(proposal_id),
            "expected_snapshot_hash": current_hash,
            "tomorrow_date": tomorrow.isoformat(),
        },
    )
    return result


@router.post("/schedule/{proposal_id}/reject")
async def reject_schedule(proposal_id: UUID, db: Database):
    proposal = await db.one("schedule_proposals", id=f"eq.{proposal_id}")
    if proposal["status"] == "rejected":
        return proposal
    if proposal["status"] != "pending":
        raise HTTPException(409, "Only pending proposals can be rejected.")
    return await db.change(
        "schedule_proposals",
        "PATCH",
        id=f"eq.{proposal_id}",
        data={"status": "rejected", "decided_at": datetime.now(timezone.utc).isoformat()},
    )


@router.post("/coach/action")
async def coach_action(body: ActionRequest, db: Database):
    if body.messages[-1].role != "user":
        raise HTTPException(422, "Send a message to the coach.")
    engine = Voice(db.client)
    if not engine.key:
        raise HTTPException(503, "Sarvam is not configured, so the AI agent is unavailable. You can still plan manually.")

    profiles = await db.rows("profiles")
    profile = profiles[0] if profiles else {}
    today = user_today(profile)
    goals = await db.rows("goals")
    tasks = await db.rows("tasks")
    context = _compact_context(profile, goals, tasks, today)

    claim("chat", db.owner)
    decision = await engine.plan_action([m.model_dump() for m in body.messages[-6:]], body.language, context)
    action = decision["action"]
    reply = decision["reply"]
    args = decision["args"]

    if action == "chat":
        return {"action": "chat", "status": "ok", "reply": reply}

    if action == "view_progress":
        return {
            "action": "view_progress",
            "status": "ok",
            "reply": reply,
            "progress": _progress_summary(goals, tasks, today),
        }

    if action == "propose_reschedule":
        if not profile:
            return {"action": "chat", "status": "ok", "reply": "Complete onboarding first so I know your daily limits."}
        tm_raw = args.get("tomorrow_minutes")
        tomorrow_minutes = int(tm_raw) if isinstance(tm_raw, (int, float)) and 0 <= int(tm_raw) <= 720 else None
        reason = str(args.get("reason") or body.messages[-1].content).strip()[:500]
        missed_ids = [
            str(t["id"]) for t in tasks
            if t.get("status") == "pending" and date.fromisoformat(str(t["scheduled_date"])) < today
        ]
        check_in_row = (await db.send("POST", "check_ins", data={
            "owner": str(db.owner),
            "check_in_date": today.isoformat(),
            "missed_task_ids": missed_ids,
            "reason": reason,
            "tomorrow_minutes": tomorrow_minutes,
        }))[0]
        proposal = await _create_proposal(
            db,
            profile,
            goals,
            tasks,
            today,
            tomorrow_minutes=tomorrow_minutes,
            reason=reason,
            check_in_id=check_in_row["id"],
        )
        return {
            "action": "propose_reschedule",
            "status": "preview",
            "reply": reply,
            "requires_confirmation": True,
            "proposal": proposal,
            "check_in": check_in_row,
        }

    if action == "complete_task":
        query = str(args.get("task_title") or body.messages[-1].content).strip()
        pending = [t for t in tasks if t.get("status") == "pending"]
        matches = _match_by_title(query, pending)
        if not matches:
            return {
                "action": "complete_task",
                "status": "not_found",
                "reply": reply if len(reply) > 10 else "I could not find a matching pending task. Please name it clearly.",
                "candidates": [{"id": t["id"], "title": t["title"], "scheduled_date": t["scheduled_date"]} for t in pending[:5]],
            }
        if len(matches) > 1:
            return {
                "action": "complete_task",
                "status": "clarify",
                "reply": "Multiple tasks match that name. Which one did you complete?",
                "candidates": [
                    {
                        "id": t["id"],
                        "goal_id": t["goal_id"],
                        "title": t["title"],
                        "scheduled_date": t["scheduled_date"],
                        "estimated_minutes": t["estimated_minutes"],
                        "priority": t.get("priority", "medium"),
                        "status": t["status"],
                    }
                    for t in matches[:5]
                ],
            }
        target = matches[0]
        return {
            "action": "complete_task",
            "status": "preview",
            "reply": reply,
            "requires_confirmation": True,
            "pending_action": {
                "type": "complete_task",
                "task_id": target["id"],
                "payload": {
                    "goal_id": target["goal_id"],
                    "title": target["title"],
                    "scheduled_date": target["scheduled_date"],
                    "estimated_minutes": target["estimated_minutes"],
                    "priority": target.get("priority", "medium"),
                    "status": "completed",
                },
                "summary": f"Mark “{target['title']}” as completed",
            },
        }

    if action == "create_task":
        active_goals = [g for g in goals if g.get("status") == "active"]
        if not active_goals:
            return {
                "action": "create_task",
                "status": "not_found",
                "reply": "Create a goal first, then I can add tasks to it.",
            }
        goal_title = str(args.get("goal_title") or "").strip()
        if goal_title:
            gmatches = _match_by_title(goal_title, active_goals)
            if len(gmatches) > 1:
                return {
                    "action": "create_task",
                    "status": "clarify",
                    "reply": "Multiple goals match that name. Which goal should this task belong to?",
                    "candidates": [{"id": g["id"], "title": g["title"]} for g in gmatches[:5]],
                }
            goal = gmatches[0] if gmatches else active_goals[0]
        elif len(active_goals) == 1:
            goal = active_goals[0]
        else:
            return {
                "action": "create_task",
                "status": "clarify",
                "reply": "Which goal should I add this task to?",
                "candidates": [{"id": g["id"], "title": g["title"]} for g in active_goals[:5]],
            }
        title = str(args.get("title") or "").strip()[:120]
        if not title:
            return {"action": "chat", "status": "ok", "reply": "What should I call this task?"}
        try:
            sched = date.fromisoformat(str(args.get("scheduled_date") or today.isoformat()))
        except ValueError:
            sched = today
        mins_raw = args.get("estimated_minutes")
        mins = int(mins_raw) if isinstance(mins_raw, (int, float)) and 1 <= int(mins_raw) <= 720 else min(30, int(profile.get("daily_minutes", 30)))
        prio: Priority = args.get("priority") if args.get("priority") in ("low", "medium", "high") else "medium"
        try:
            validated = Task(
                goal_id=goal["id"],
                title=title,
                scheduled_date=sched,
                estimated_minutes=mins,
                priority=prio,
            )
        except ValidationError:
            return {"action": "chat", "status": "ok", "reply": "Please give a valid task title, date and duration."}
        return {
            "action": "create_task",
            "status": "preview",
            "reply": reply,
            "requires_confirmation": True,
            "pending_action": {
                "type": "create_task",
                "payload": validated.model_dump(mode="json"),
                "goal_title": goal["title"],
                "summary": f"Add “{validated.title}” ({validated.estimated_minutes} min) on {validated.scheduled_date.isoformat()} under “{goal['title']}”",
            },
        }

    if action == "create_goal":
        title = str(args.get("title") or "").strip()[:120]
        if not title:
            return {"action": "chat", "status": "ok", "reply": "What goal would you like to create?"}
        try:
            due = date.fromisoformat(str(args.get("due_date") or (today + timedelta(days=14)).isoformat()))
        except ValueError:
            due = today + timedelta(days=14)
        if due < today:
            due = today + timedelta(days=14)
        mins_raw = args.get("daily_minutes")
        mins = int(mins_raw) if isinstance(mins_raw, (int, float)) and 1 <= int(mins_raw) <= 720 else int(profile.get("daily_minutes", 30))
        prio = args.get("priority") if args.get("priority") in ("low", "medium", "high") else "medium"
        desc = str(args.get("description") or "").strip()[:1000]
        try:
            validated = Goal(
                title=title,
                description=desc,
                start_date=today,
                due_date=due,
                daily_minutes=mins,
                priority=prio,
            )
        except ValidationError:
            return {"action": "chat", "status": "ok", "reply": "Please give a valid goal title, deadline and daily minutes."}
        return {
            "action": "create_goal",
            "status": "preview",
            "reply": reply,
            "requires_confirmation": True,
            "pending_action": {
                "type": "create_goal",
                "payload": validated.model_dump(mode="json"),
                "summary": f"Create goal “{validated.title}” ({validated.daily_minutes} min/day, due {validated.due_date.isoformat()})",
            },
        }

    return {"action": "chat", "status": "ok", "reply": reply}
