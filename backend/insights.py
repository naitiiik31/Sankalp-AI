"""Day 4 deterministic analytics and evidence-based procrastination insights (zero LLM calls)."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends

from .agent import user_today
from .scheduler import overdue_tasks
from .store import Store, verified_store


Database = Annotated[Store, Depends(verified_store)]
router = APIRouter(prefix="/insights")

MIN_DUE_TASKS = 5
MIN_DUE_DAYS = 3
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def compute_streak(tasks: list[dict], today: date) -> int:
    completed_dates = {
        date.fromisoformat(str(t["scheduled_date"]))
        for t in tasks
        if t.get("status") == "completed"
    }
    cursor = today if today in completed_dates else today - timedelta(days=1)
    streak = 0
    while cursor in completed_dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def _rate_row(label: str, overdue: int, due: int, **extra) -> dict:
    return {
        "label": label,
        "overdue": overdue,
        "due": due,
        "overdue_rate_pct": round((overdue / due) * 100) if due > 0 else None,
        **extra,
    }


def compute_insights(
    goals: list[dict],
    tasks: list[dict],
    check_ins: list[dict],
    history: list[dict],
    today: date,
    *,
    days: int = 14,
) -> dict:
    """Compute grounded analytics from persisted rows only.

    Pattern insights require at least 5 due tasks across at least 3 distinct dates.
    Never infers causes, diagnoses, or fabricates history.
    """
    days = max(7, min(int(days), 30))
    period_start = today - timedelta(days=days - 1)
    goal_titles = {str(g["id"]): g["title"] for g in goals}
    task_titles = {str(t["id"]): t["title"] for t in tasks}

    # Daily completed / planned counts and minutes inside the trailing window.
    by_date: list[dict] = []
    daily_map: dict[str, list[dict]] = defaultdict(list)
    for t in tasks:
        daily_map[str(t["scheduled_date"])].append(t)

    for offset in range(days):
        d = period_start + timedelta(days=offset)
        ds = d.isoformat()
        day_rows = daily_map.get(ds, [])
        completed_rows = [r for r in day_rows if r.get("status") == "completed"]
        by_date.append({
            "date": ds,
            "scheduled_count": len(day_rows),
            "completed_count": len(completed_rows),
            "scheduled_minutes": sum(int(r.get("estimated_minutes") or 0) for r in day_rows),
            "completed_minutes": sum(int(r.get("estimated_minutes") or 0) for r in completed_rows),
        })

    total_scheduled = len(tasks)
    total_completed = sum(1 for t in tasks if t.get("status") == "completed")
    completion_rate = round((total_completed / total_scheduled) * 100) if total_scheduled > 0 else None
    overdue = overdue_tasks(tasks, today)
    overdue_ids = {str(t["id"]) for t in overdue}

    # Due tasks are tasks with scheduled_date <= today (past + today).
    due_tasks = [t for t in tasks if date.fromisoformat(str(t["scheduled_date"])) <= today]
    distinct_due_days = len({str(t["scheduled_date"]) for t in due_tasks})
    sufficient_data = len(due_tasks) >= MIN_DUE_TASKS and distinct_due_days >= MIN_DUE_DAYS

    # Overdue breakdowns (computed with explicit denominators).
    goal_counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    prio_counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    weekday_counts: dict[int, list[int]] = defaultdict(lambda: [0, 0])

    for t in due_tasks:
        is_over = 1 if str(t["id"]) in overdue_ids else 0
        gid = str(t["goal_id"])
        goal_counts[gid][0] += is_over
        goal_counts[gid][1] += 1
        prio = str(t.get("priority") or "medium")
        prio_counts[prio][0] += is_over
        prio_counts[prio][1] += 1
        wd = date.fromisoformat(str(t["scheduled_date"])).weekday()
        weekday_counts[wd][0] += is_over
        weekday_counts[wd][1] += 1

    by_goal = [
        _rate_row(goal_titles.get(gid, "Goal"), ov, due, goal_id=gid)
        for gid, (ov, due) in sorted(goal_counts.items(), key=lambda item: (-item[1][0], -item[1][1]))
    ]
    by_priority = [
        _rate_row(prio.capitalize(), prio_counts[prio][0], prio_counts[prio][1], priority=prio)
        for prio in ("high", "medium", "low")
        if prio_counts[prio][1] > 0
    ]
    by_weekday = [
        _rate_row(WEEKDAYS[wd], weekday_counts[wd][0], weekday_counts[wd][1], weekday=wd)
        for wd in range(7)
        if weekday_counts[wd][1] > 0
    ]

    # Recurring missed tasks from stored check-ins + overdue counts by task title.
    missed_counter: Counter[str] = Counter()
    reason_counter: Counter[str] = Counter()
    for ci in check_ins:
        for tid in ci.get("missed_task_ids") or []:
            title = task_titles.get(str(tid))
            if title:
                missed_counter[title] += 1
        reason = str(ci.get("reason") or "").strip()
        if reason:
            reason_counter[reason] += 1
    for t in overdue:
        missed_counter[t["title"]] += 1

    recurring_missed = [
        {"title": title, "count": count}
        for title, count in missed_counter.most_common(5)
        if count >= 2
    ]
    reported_reasons = [
        {"reason": reason, "count": count}
        for reason, count in reason_counter.most_common(5)
    ]

    # Grounded suggestions strictly gated on sufficient data.
    suggestions: list[str] = []
    if sufficient_data:
        worst_prio = max((p for p in by_priority if p["due"] >= 2 and p["overdue"] > 0), key=lambda p: p["overdue_rate_pct"] or 0, default=None)
        if worst_prio:
            suggestions.append(
                f"{worst_prio['label']}-priority tasks have the highest overdue rate "
                f"({worst_prio['overdue']}/{worst_prio['due']}, {worst_prio['overdue_rate_pct']}%). "
                "Consider scheduling one before lower-priority work."
            )
        worst_day = max((d for d in by_weekday if d["due"] >= 2 and d["overdue"] > 0), key=lambda d: d["overdue_rate_pct"] or 0, default=None)
        if worst_day:
            suggestions.append(
                f"{worst_day['label']} shows {worst_day['overdue']}/{worst_day['due']} overdue tasks "
                f"({worst_day['overdue_rate_pct']}%). Check if your daily minutes limit on {worst_day['label']} is realistic."
            )
        if recurring_missed:
            top = recurring_missed[0]
            suggestions.append(
                f"“{top['title']}” appeared {top['count']} times in overdue/missed check-ins. "
                "Try breaking it into a smaller, easier first step."
            )
        if not suggestions and completion_rate is not None:
            suggestions.append(
                f"No overdue pattern detected across {len(due_tasks)} due tasks over {distinct_due_days} days. "
                "Keep your daily pace steady."
            )

    return {
        "period": {"start": period_start.isoformat(), "end": today.isoformat(), "days": days},
        "summary": {
            "total_scheduled": total_scheduled,
            "total_completed": total_completed,
            "completion_rate_pct": completion_rate,
            "overdue_count": len(overdue),
            "due_tasks_count": len(due_tasks),
            "distinct_due_days": distinct_due_days,
            "streak_days": compute_streak(tasks, today),
            "completed_minutes": sum(int(t.get("estimated_minutes") or 0) for t in tasks if t.get("status") == "completed"),
            "scheduled_minutes": sum(int(t.get("estimated_minutes") or 0) for t in tasks),
        },
        "daily": by_date,
        "patterns": {
            "sufficient_data": sufficient_data,
            "min_due_tasks": MIN_DUE_TASKS,
            "min_due_days": MIN_DUE_DAYS,
            "due_tasks_count": len(due_tasks),
            "distinct_due_days": distinct_due_days,
            "message": None if sufficient_data else (
                f"Insufficient data for procrastination patterns. Need at least {MIN_DUE_TASKS} due tasks "
                f"across {MIN_DUE_DAYS} days (currently {len(due_tasks)} due across {distinct_due_days} day(s))."
            ),
            "by_goal": by_goal,
            "by_priority": by_priority,
            "by_weekday": by_weekday,
            "recurring_missed": recurring_missed,
            "reported_reasons": reported_reasons,
            "suggestions": suggestions,
        },
        "recent_schedule_changes": history[:10],
        "recent_check_ins": check_ins[:10],
    }


@router.get("")
async def get_insights(db: Database, days: int = 14):
    profiles = await db.rows("profiles")
    profile = profiles[0] if profiles else {}
    today = user_today(profile)
    goals = await db.rows("goals")
    tasks = await db.rows("tasks")
    check_ins = await db.rows("check_ins")
    check_ins.sort(key=lambda r: (str(r.get("check_in_date", "")), str(r.get("created_at", ""))), reverse=True)
    history = await db.rows("schedule_history")
    history.sort(key=lambda r: str(r.get("applied_at", "")), reverse=True)
    return compute_insights(goals, tasks, check_ins, history, today, days=days)
