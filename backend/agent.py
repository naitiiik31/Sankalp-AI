from datetime import date, datetime, timedelta, timezone
import re
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from .models import Goal, Priority, Profile, Task
from .sarvam import Voice
from .scheduler import compute_snapshot_hash, overdue_tasks, propose_recovery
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


_FILLER_TOKENS = {
    # English
    "a", "an", "the", "my", "this", "that", "one", "task", "tasks", "work", "item",
    "it", "complete", "completed", "done", "finish", "finished", "mark", "as", "please",
    "can", "you", "could", "i", "have", "has", "had", "is", "was", "to", "for", "of",
    "in", "on", "me", "just", "now", "today", "already",
    # Hinglish / Hindi (Romanized)
    "mera", "meri", "mere", "woh", "wo", "wahi", "ye", "yeh", "yahi", "wala", "wali",
    "wale", "kar", "karo", "kardo", "karna", "kr", "krdo", "do", "de", "dijiye", "ho",
    "gaya", "gayi", "gaye", "hua", "hui", "hue", "khatam", "pura", "poora", "poori",
    "abhi", "aaj", "bhai", "yaar", "ek", "koi", "bhi", "na", "hai", "hain",
    "ko", "ka", "ki", "ke", "se",
}


def _distinctive_tokens(text: str) -> set[str]:
    return {
        tok for tok in re.findall(r"[^\W_]+", text.lower())
        if len(tok) >= 2 and tok not in _FILLER_TOKENS
    }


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
    q_tokens = _distinctive_tokens(q)
    if not q_tokens:
        return []
    return [item for item in items if q_tokens <= _distinctive_tokens(item["title"])]


def _task_candidate(task: dict) -> dict:
    return {
        "id": task["id"],
        "goal_id": task["goal_id"],
        "title": task["title"],
        "scheduled_date": task["scheduled_date"],
        "estimated_minutes": task["estimated_minutes"],
        "priority": task.get("priority", "medium"),
        "status": task["status"],
    }


def _is_latin_message(text: str) -> bool:
    return bool(re.search(r"[a-zA-Z]", text)) and not bool(re.search(r"[\u0900-\u0D7F]", text))


def _is_grounded_in_message(task: dict, user_message: str, user_tokens: set[str]) -> bool:
    """True only if the user's message actually mentions a distinctive part of the task title."""
    norm_title = _normalize(task["title"])
    norm_msg = _normalize(user_message)
    if norm_title and norm_title in norm_msg:
        return True
    task_tokens = _distinctive_tokens(task["title"])
    return bool(user_tokens & task_tokens)


def _resolve_complete_task(query: str, user_message: str, pending: list[dict]) -> tuple[str, list[dict]]:
    """Safely resolve a complete_task request against owned pending tasks.

    Returns (outcome, matches) where outcome is one of: 'match', 'clarify', 'not_found'.
    Never guesses when the user's request is vague or matches multiple tasks.
    """
    if not pending:
        return "not_found", []

    query = query.strip()
    user_tokens = _distinctive_tokens(user_message)
    latin = _is_latin_message(user_message)

    # Vague Latin/Hinglish command (e.g. "Mera woh wala task complete kar do."): never guess.
    if latin and not user_tokens:
        return "clarify", pending[:5]

    if latin and user_tokens:
        msg_matches = _match_by_title(" ".join(user_tokens), pending)
        if not query:
            if len(msg_matches) == 1:
                return "match", msg_matches
            if len(msg_matches) > 1:
                return "clarify", msg_matches[:5]
            return "not_found", []

        query_matches = _match_by_title(query, pending)
        if len(query_matches) > 1:
            return "clarify", query_matches[:5]

        if len(query_matches) == 1:
            chosen = query_matches[0]
            # Reject an LLM guess that is not grounded in what the user actually said.
            if not _is_grounded_in_message(chosen, user_message, user_tokens):
                if len(msg_matches) > 1:
                    return "clarify", msg_matches[:5]
                if len(msg_matches) == 1:
                    return "match", msg_matches
                return "not_found", []
            # If the user's own wording matches multiple tasks, do not trust LLM narrowing.
            if len(msg_matches) > 1:
                return "clarify", msg_matches[:5]
            return "match", query_matches

        # query matched nothing among pending tasks; do not guess another task.
        return "not_found", []

    # Non-Latin script (e.g. Devanagari/Gujarati): require explicit task_title from LLM.
    if not query:
        return "clarify", pending[:5]
    query_matches = _match_by_title(query, pending)
    if not query_matches:
        return "not_found", []
    if len(query_matches) > 1:
        return "clarify", query_matches[:5]
    return "match", query_matches


def _progress_summary(goals: list[dict], tasks: list[dict], today: date) -> dict:
    active_goals = sum(1 for g in goals if g.get("status") == "active")
    completed_tasks = sum(1 for t in tasks if t.get("status") == "completed")
    pending_tasks = sum(1 for t in tasks if t.get("status") == "pending")
    overdue = overdue_tasks(tasks, today)
    today_tasks = [t for t in tasks if str(t["scheduled_date"]) == today.isoformat()]
    today_done = sum(1 for t in today_tasks if t.get("status") == "completed")
    total = completed_tasks + pending_tasks
    rate = round((completed_tasks / total) * 100) if total else None
    return {
        "active_goals": active_goals,
        "completed_tasks": completed_tasks,
        "pending_tasks": pending_tasks,
        "overdue_tasks": len(overdue),
        "today_done": today_done,
        "today_total": len(today_tasks),
        "completion_rate_pct": rate,
    }


def _compact_context(profile: dict, goals: list[dict], tasks: list[dict], today: date) -> dict:
    active_goals = [g for g in goals if g.get("status") == "active"][:8]
    goal_titles = {str(g["id"]): g["title"] for g in goals}
    pending = [t for t in tasks if t.get("status") == "pending"]
    overdue = overdue_tasks(tasks, today)
    overdue_by_goal: dict[str, int] = {}
    for t in overdue:
        label = goal_titles.get(str(t["goal_id"]), str(t["goal_id"]))
        overdue_by_goal[label] = overdue_by_goal.get(label, 0) + 1
    recent_done = [t for t in tasks if t.get("status") == "completed"][:5]
    return {
        "today": today.isoformat(),
        "name": profile.get("name"),
        "daily_minutes": profile.get("daily_minutes"),
        "rest_days": profile.get("rest_days", []),
        "active_goals": [
            {"id": g["id"], "title": g["title"], "due_date": g["due_date"], "priority": g.get("priority", "medium")}
            for g in active_goals
        ],
        "overdue_count": len(overdue),
        "overdue_by_goal": overdue_by_goal,
        "pending_tasks": [
            {
                "title": t["title"],
                "goal_title": goal_titles.get(str(t["goal_id"]), ""),
                "date": t["scheduled_date"],
                "minutes": t["estimated_minutes"],
                "priority": t.get("priority", "medium"),
            }
            for t in pending[:15]
        ],
        "recent_completed": [t["title"] for t in recent_done],
    }


def _resolve_goal_for_recovery(goal_title: str, goals: list[dict]) -> tuple[str, list[dict]]:
    """Resolve an optional goal filter for recovery strictly against owned goals."""
    query = goal_title.strip()
    if not query:
        return "none", []
    matches = _match_by_title(query, goals)
    if not matches:
        return "not_found", []
    if len(matches) > 1:
        return "clarify", matches[:5]
    return "match", matches


class CheckInRequest(BaseModel):
    check_in_date: date | None = None
    missed_task_ids: list[UUID] = Field(default_factory=list, max_length=50)
    reason: str = Field(default="", max_length=500)
    tomorrow_minutes: int | None = Field(default=None, ge=0, le=720)


class ProposeRequest(BaseModel):
    goal_id: UUID | None = None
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
    goal_id: str | None = None,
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
        goal_id=goal_id,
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

    scoped_goal_id = None
    if body.goal_id is not None:
        await db.one("goals", id=f"eq.{body.goal_id}")
        scoped_goal_id = str(body.goal_id)

    missed_ids = [str(tid) for tid in body.missed_task_ids] if body.missed_task_ids is not None else None
    return await _create_proposal(
        db,
        profile,
        goals,
        tasks,
        today,
        goal_id=scoped_goal_id,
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

    tasks_by_id = {str(t["id"]): t for t in tasks}
    for change in proposal.get("changes") or []:
        task_row = tasks_by_id.get(str(change.get("task_id")))
        if not task_row or task_row.get("status") != "pending":
            raise HTTPException(409, "A task in this proposal is no longer pending. Generate a fresh recovery plan.")
        if str(task_row.get("goal_id")) != str(change.get("goal_id")):
            raise HTTPException(409, "A task's goal changed since this proposal was created. Generate a fresh recovery plan.")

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

        raw_goal_title = args.get("goal_title")
        goal_title = str(raw_goal_title).strip() if isinstance(raw_goal_title, str) else ""
        goal_outcome, goal_matches = _resolve_goal_for_recovery(goal_title, goals)
        if goal_outcome == "not_found":
            return {
                "action": "propose_reschedule",
                "status": "not_found",
                "reply": f"I could not find a goal matching “{goal_title}”. Please pick one of your goals.",
                "requires_confirmation": False,
                "candidates": [{"id": g["id"], "title": g["title"]} for g in goals[:5]],
            }
        if goal_outcome == "clarify":
            names = ", ".join(f"“{g['title']}”" for g in goal_matches)
            return {
                "action": "propose_reschedule",
                "status": "clarify",
                "reply": f"Multiple goals match “{goal_title}”. Which goal should I analyze? {names}",
                "requires_confirmation": False,
                "candidates": [{"id": g["id"], "title": g["title"]} for g in goal_matches],
            }

        scoped_goal = goal_matches[0] if goal_outcome == "match" else None
        scoped_goal_id = str(scoped_goal["id"]) if scoped_goal else None

        # Use the single shared deterministic overdue helper (strictly scheduled_date < today & pending).
        missed = overdue_tasks(tasks, today, goal_id=scoped_goal_id)
        pending_in_scope = [
            t for t in tasks
            if t.get("status") == "pending"
            and (scoped_goal_id is None or str(t.get("goal_id")) == scoped_goal_id)
        ]

        if not missed:
            scope_label = f" in “{scoped_goal['title']}”" if scoped_goal else ""
            claimed_raw = args.get("missed_days")
            claimed_note = (
                f" Your message mentioned {int(claimed_raw)} missed day(s), but your planner has no overdue incomplete tasks before {today.isoformat()}."
                if isinstance(claimed_raw, (int, float)) and int(claimed_raw) > 0
                else ""
            )
            return {
                "action": "propose_reschedule",
                "status": "ok",
                "reply": (
                    f"No overdue tasks were found{scope_label} as of {today.isoformat()} "
                    f"({len(pending_in_scope)} pending, 0 overdue). Today's and future tasks are not overdue.{claimed_note} "
                    "If you want to reschedule specific upcoming tasks, tell me which dates or tasks to move."
                ),
                "requires_confirmation": False,
                "overdue_count": 0,
                "goal_id": scoped_goal_id,
            }

        tm_raw = args.get("tomorrow_minutes")
        tomorrow_minutes = int(tm_raw) if isinstance(tm_raw, (int, float)) and 0 <= int(tm_raw) <= 720 else None
        reason = str(args.get("reason") or body.messages[-1].content).strip()[:500]
        missed_ids = [str(t["id"]) for t in missed]
        distinct_dates = sorted({str(t["scheduled_date"]) for t in missed})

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
            goal_id=scoped_goal_id,
            tomorrow_minutes=tomorrow_minutes,
            missed_task_ids=missed_ids,
            reason=reason,
            check_in_id=check_in_row["id"],
        )

        scope_label = f" in “{scoped_goal['title']}”" if scoped_goal else ""
        claimed_raw = args.get("missed_days")
        discrepancy = ""
        if isinstance(claimed_raw, (int, float)) and int(claimed_raw) > len(distinct_dates):
            discrepancy = (
                f" Note: you mentioned {int(claimed_raw)} missed day(s), "
                f"but only {len(distinct_dates)} past date(s) have incomplete tasks."
            )
        grounded_reply = (
            f"Found {len(missed)} overdue task(s) across {len(distinct_dates)} past date(s){scope_label}.{discrepancy} "
            "Review the recovery proposal below and approve or reject it."
        )
        return {
            "action": "propose_reschedule",
            "status": "preview",
            "reply": grounded_reply,
            "requires_confirmation": True,
            "overdue_count": len(missed),
            "goal_id": scoped_goal_id,
            "proposal": proposal,
            "check_in": check_in_row,
        }

    if action == "complete_task":
        raw_title = args.get("task_title")
        query = str(raw_title).strip() if isinstance(raw_title, str) else ""
        pending = [t for t in tasks if t.get("status") == "pending"]
        outcome, matches = _resolve_complete_task(query, body.messages[-1].content, pending)
        if outcome == "not_found":
            return {
                "action": "complete_task",
                "status": "not_found",
                "reply": (
                    "I could not find a matching pending task. Please name the task you completed."
                    if not pending else
                    "I could not find a matching pending task. Please tell me the exact task name."
                ),
                "requires_confirmation": False,
                "candidates": [_task_candidate(t) for t in pending[:5]],
            }
        if outcome == "clarify":
            names = ", ".join(f"“{t['title']}”" for t in matches)
            return {
                "action": "complete_task",
                "status": "clarify",
                "reply": f"Which task did you mean? Please pick one: {names}",
                "requires_confirmation": False,
                "candidates": [_task_candidate(t) for t in matches],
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
