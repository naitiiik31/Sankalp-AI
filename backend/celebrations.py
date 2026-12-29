"""Day 5 v0.5: Idempotent task-completion milestones + energy-aware check-in & proposal API."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .agent import user_today
from .insights import compute_streak
from .scheduler import propose_energy_plan
from .store import Store, verified_store


Database = Annotated[Store, Depends(verified_store)]
router = APIRouter()

PROPOSAL_TTL_HOURS = 24
EnergyLevel = Literal["low", "medium", "high"]

STREAK_MILESTONES = [
    (3, "streak_3", "3-day streak"),
    (7, "streak_7", "7-day streak"),
    (14, "streak_14", "14-day streak"),
    (30, "streak_30", "30-day streak"),
]


def _best_streak(tasks: list[dict]) -> int:
    dates = sorted({
        date.fromisoformat(str(t["scheduled_date"]))
        for t in tasks
        if t.get("status") == "completed"
    })
    if not dates:
        return 0
    best = run = 1
    for prev, curr in zip(dates, dates[1:]):
        if (curr - prev).days == 1:
            run += 1
            if run > best:
                best = run
        else:
            run = 1
    return best


def _week_bounds(today: date) -> tuple[date, date]:
    start = today - timedelta(days=today.weekday())
    return start, start + timedelta(days=6)


def compute_milestones(goals: list[dict], tasks: list[dict], today: date) -> tuple[list[dict], dict]:
    """Deterministically derive earned milestones, daily summary, next milestone & weekly summary."""
    completed_tasks = [t for t in tasks if t.get("status") == "completed"]
    today_str = today.isoformat()
    today_tasks = [t for t in tasks if str(t["scheduled_date"]) == today_str]
    today_completed = sum(1 for t in today_tasks if t.get("status") == "completed")
    today_total = len(today_tasks)
    today_remaining = max(0, today_total - today_completed)
    today_pct = round((today_completed / today_total) * 100) if today_total else 0

    streak = compute_streak(tasks, today)
    best_streak = _best_streak(tasks)

    by_day: dict[str, list[dict]] = defaultdict(list)
    for t in tasks:
        by_day[str(t["scheduled_date"])].append(t)
    full_days = sum(1 for rows in by_day.values() if rows and all(r.get("status") == "completed" for r in rows))

    earned: list[dict] = []
    if len(completed_tasks) >= 1:
        earned.append({"milestone_key": "first_task", "title": "First task completed", "category": "task"})
    if today_completed >= 3:
        earned.append({"milestone_key": "daily_3", "title": "3 tasks completed in a day", "category": "daily"})
    if today_completed >= 5:
        earned.append({"milestone_key": "daily_5", "title": "5 tasks completed in a day", "category": "daily"})
    if full_days >= 1:
        earned.append({"milestone_key": "first_full_day", "title": "First full day completed", "category": "daily"})

    for target, key, label in STREAK_MILESTONES:
        if best_streak >= target:
            earned.append({"milestone_key": key, "title": label, "category": "streak"})

    for goal in goals:
        gid = str(goal["id"])
        goal_tasks = [t for t in tasks if str(t["goal_id"]) == gid]
        if goal.get("status") == "completed" or (goal_tasks and all(t.get("status") == "completed" for t in goal_tasks)):
            earned.append({
                "milestone_key": f"goal_completed:{gid}",
                "title": f"Goal completed: {goal['title']}"[:120],
                "category": "goal",
            })

    # Next milestone progress
    earned_keys = {m["milestone_key"] for m in earned}
    next_milestone = None
    if "first_task" not in earned_keys:
        next_milestone = {"label": "First task completed", "current": 0, "target": 1}
    elif "daily_3" not in earned_keys:
        next_milestone = {"label": "3 tasks in one day", "current": today_completed, "target": 3}
    else:
        for target, key, label in STREAK_MILESTONES:
            if key not in earned_keys:
                next_milestone = {"label": label, "current": streak, "target": target}
                break

    week_start, week_end = _week_bounds(today)
    week_completed = sum(
        1 for t in completed_tasks
        if week_start <= date.fromisoformat(str(t["scheduled_date"])) <= week_end
    )
    if week_completed >= 10:
        weekly_msg = "Strong momentum this week — keep protecting your daily pace."
    elif week_completed >= 4:
        weekly_msg = "Solid consistency this week. Small steps compound fast."
    elif week_completed >= 1:
        weekly_msg = "You showed up this week. One focused task keeps the streak alive."
    else:
        weekly_msg = "Start with one small task today to kick off this week's momentum."

    summary = {
        "today_summary": {
            "completed": today_completed,
            "remaining": today_remaining,
            "total": today_total,
            "completion_pct": today_pct,
            "streak_days": streak,
        },
        "next_milestone": next_milestone,
        "weekly_summary": {
            "week_start": week_start.isoformat(),
            "week_end": week_end.isoformat(),
            "completed_this_week": week_completed,
            "best_streak": best_streak,
            "message": weekly_msg,
        },
    }
    return earned, summary


async def _sync_achievements(db: Store, *, record_new: bool = True) -> dict:
    profiles = await db.rows("profiles")
    profile = profiles[0] if profiles else {}
    today = user_today(profile)
    goals = await db.rows("goals")
    tasks = await db.rows("tasks")

    earned_candidates, summary = compute_milestones(goals, tasks, today)
    existing = await db.rows("user_achievements")
    existing_keys = {row["milestone_key"] for row in existing}

    newly_earned: list[dict] = []
    if record_new:
        for item in earned_candidates:
            if item["milestone_key"] in existing_keys:
                continue
            rows = await db.send(
                "POST",
                "user_achievements",
                params={"on_conflict": "owner,milestone_key"},
                data={
                    "owner": str(db.owner),
                    "milestone_key": item["milestone_key"],
                    "title": item["title"],
                    "category": item["category"],
                    "achieved_date": today.isoformat(),
                },
                prefer="resolution=ignore-duplicates,return=representation",
            )
            if rows:
                newly_earned.append(rows[0])
                existing.append(rows[0])
                existing_keys.add(item["milestone_key"])

    week_start, week_end = _week_bounds(today)
    week_milestones = [
        row for row in existing
        if week_start <= date.fromisoformat(str(row["achieved_date"])) <= week_end
    ]
    summary["weekly_summary"]["milestones_this_week"] = len(week_milestones)
    summary["weekly_summary"]["achieved_titles"] = [r["title"] for r in week_milestones[:6]]

    return {
        "newly_earned": newly_earned,
        "all_achievements": sorted(existing, key=lambda r: str(r.get("achieved_date", "")), reverse=True),
        **summary,
    }


@router.get("/achievements")
async def get_achievements(db: Database):
    return await _sync_achievements(db, record_new=True)


@router.post("/achievements/evaluate")
async def evaluate_achievements(db: Database):
    return await _sync_achievements(db, record_new=True)


class EnergyCheckInRequest(BaseModel):
    energy_level: EnergyLevel
    available_minutes: int = Field(ge=0, le=720)


class EnergyProposeRequest(BaseModel):
    energy_level: EnergyLevel
    available_minutes: int = Field(ge=0, le=720)
    horizon_days: int = Field(default=14, ge=2, le=30)


@router.get("/energy/today")
async def get_today_energy(db: Database):
    profiles = await db.rows("profiles")
    today = user_today(profiles[0] if profiles else {})
    rows = await db.rows("energy_check_ins", check_in_date=f"eq.{today.isoformat()}")
    return rows[0] if rows else None


@router.put("/energy/today")
async def save_today_energy(body: EnergyCheckInRequest, db: Database):
    profiles = await db.rows("profiles")
    today = user_today(profiles[0] if profiles else {})
    payload = {
        "owner": str(db.owner),
        "check_in_date": today.isoformat(),
        "energy_level": body.energy_level,
        "available_minutes": body.available_minutes,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    rows = await db.send(
        "POST",
        "energy_check_ins",
        params={"on_conflict": "owner,check_in_date"},
        data=payload,
        prefer="resolution=merge-duplicates,return=representation",
    )
    return rows[0]


@router.get("/energy/history")
async def list_energy_history(db: Database):
    rows = await db.rows("energy_check_ins")
    rows.sort(key=lambda r: str(r.get("check_in_date", "")), reverse=True)
    return rows[:14]


@router.post("/schedule/energy-propose", status_code=201)
async def propose_energy_schedule(body: EnergyProposeRequest, db: Database):
    """Save today's energy check-in & generate a pending human-approved schedule proposal."""
    profiles = await db.rows("profiles")
    if not profiles:
        raise HTTPException(409, "Complete onboarding before generating an energy-aware plan.")
    profile = profiles[0]
    today = user_today(profile)
    goals = await db.rows("goals")
    tasks = await db.rows("tasks")

    # Persist today's energy check-in (one row per user per day).
    await db.send(
        "POST",
        "energy_check_ins",
        params={"on_conflict": "owner,check_in_date"},
        data={
            "owner": str(db.owner),
            "check_in_date": today.isoformat(),
            "energy_level": body.energy_level,
            "available_minutes": body.available_minutes,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
        prefer="resolution=merge-duplicates,return=representation",
    )

    plan = propose_energy_plan(
        profile,
        goals,
        tasks,
        today,
        energy_level=body.energy_level,
        available_minutes=body.available_minutes,
        horizon_days=body.horizon_days,
    )

    existing = await db.rows("schedule_proposals", select="version")
    version = max((int(p.get("version", 1)) for p in existing), default=0) + 1
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=PROPOSAL_TTL_HOURS)).isoformat()
    reason = f"Energy-aware plan ({body.energy_level} energy, {body.available_minutes} min available today)"

    created = (await db.send("POST", "schedule_proposals", data={
        "owner": str(db.owner),
        "status": "pending",
        "version": version,
        "expires_at": expires_at,
        "reason": reason,
        "tomorrow_minutes": None,
        "changes": plan["changes"],
        "unscheduled": plan["unscheduled"],
        "day_capacity": plan["day_capacity"],
        "snapshot_hash": plan["snapshot_hash"],
    }))[0]

    return {
        "proposal": created,
        "energy_level": plan["energy_level"],
        "available_minutes": plan["available_minutes"],
        "selected_today": plan["selected_today"],
    }
