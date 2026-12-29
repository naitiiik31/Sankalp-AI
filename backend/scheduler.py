import hashlib
import json
from collections import Counter
from datetime import date, timedelta

PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}


def compute_snapshot_hash(profile: dict, goals: list[dict], tasks: list[dict]) -> str:
    """Deterministic hash of profile availability, goal deadlines, and task states/dates."""
    payload = {
        "daily_minutes": profile.get("daily_minutes"),
        "rest_days": sorted(profile.get("rest_days") or []),
        "goals": sorted(
            [(str(g["id"]), str(g["due_date"]), g.get("status")) for g in goals]
        ),
        "tasks": sorted(
            [
                (
                    str(t["id"]),
                    str(t["goal_id"]),
                    str(t["scheduled_date"]),
                    int(t["estimated_minutes"]),
                    t.get("priority", "medium"),
                    t.get("status", "pending"),
                    str(t["depends_on_task_id"]) if t.get("depends_on_task_id") else "",
                )
                for t in tasks
            ]
        ),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def _topological_sort(missed: list[dict], all_by_id: dict[str, dict], goal_due: dict[str, date]) -> tuple[list[dict], list[dict]]:
    """Order missed tasks so prerequisites precede dependents. Returns (ordered, cyclic)."""
    missed_ids = {str(t["id"]) for t in missed}

    def sort_key(task: dict):
        gid = str(task["goal_id"])
        due = goal_due.get(gid, date.max)
        return (
            PRIORITY_RANK.get(task.get("priority", "medium"), 1),
            due,
            date.fromisoformat(str(task["scheduled_date"])),
            str(task["id"]),
        )

    remaining = {str(t["id"]): t for t in missed}
    ordered: list[dict] = []
    placed: set[str] = set()

    while remaining:
        ready = []
        for tid, task in remaining.items():
            dep_id = str(task["depends_on_task_id"]) if task.get("depends_on_task_id") else None
            if not dep_id or dep_id not in missed_ids or dep_id in placed:
                ready.append(task)
        if not ready:
            # Cycle among remaining missed tasks.
            cyclic = sorted(remaining.values(), key=sort_key)
            return ordered, cyclic
        ready.sort(key=sort_key)
        chosen = ready[0]
        tid = str(chosen["id"])
        ordered.append(chosen)
        placed.add(tid)
        del remaining[tid]

    return ordered, []


def overdue_tasks(tasks: list[dict], today: date, *, goal_id: str | None = None) -> list[dict]:
    """Single source of truth for overdue detection.

    A task is overdue only if status == 'pending' and scheduled_date < today.
    Today's tasks, future tasks, and completed tasks are never overdue.
    """
    target_goal = str(goal_id) if goal_id is not None else None
    result = []
    for task in tasks:
        if task.get("status") != "pending":
            continue
        if target_goal is not None and str(task.get("goal_id")) != target_goal:
            continue
        if date.fromisoformat(str(task["scheduled_date"])) < today:
            result.append(task)
    return result


def propose_recovery(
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
) -> dict:
    """Deterministic single-scheduler backlog recovery.

    - Preserves completed tasks, rest days, goal deadlines, and daily limits across goals.
    - When `goal_id` is given, only reschedules pending tasks belonging to that goal.
    - Schedules whole tasks (no splitting) within [today, today + horizon_days - 1].
    - Never silently drops tasks or extends deadlines; unplaceable tasks are returned in `unscheduled`.
    """
    horizon_days = max(1, min(int(horizon_days), 30))
    daily_limit = int(profile["daily_minutes"])
    rest_days = set(profile.get("rest_days") or [])
    tomorrow = today + timedelta(days=1)
    horizon_end = today + timedelta(days=horizon_days - 1)
    scoped_goal = str(goal_id) if goal_id is not None else None

    goal_due: dict[str, date] = {str(g["id"]): date.fromisoformat(str(g["due_date"])) for g in goals}
    all_by_id: dict[str, dict] = {str(t["id"]): t for t in tasks}

    if missed_task_ids is not None:
        wanted = {str(tid) for tid in missed_task_ids}
        missed = [
            t for t in tasks
            if str(t["id"]) in wanted
            and t.get("status") == "pending"
            and (scoped_goal is None or str(t.get("goal_id")) == scoped_goal)
        ]
    else:
        missed = overdue_tasks(tasks, today, goal_id=scoped_goal)

    missed_ids = {str(t["id"]) for t in missed}

    # Build day limits and booked minutes across the horizon.
    day_limit: dict[date, int] = {}
    booked_before: Counter[date] = Counter()
    booked_after: Counter[date] = Counter()

    for i in range(horizon_days):
        d = today + timedelta(days=i)
        if d.weekday() in rest_days:
            day_limit[d] = 0
        elif tomorrow_minutes is not None and d == tomorrow:
            day_limit[d] = int(tomorrow_minutes)
        else:
            day_limit[d] = daily_limit

    for t in tasks:
        if str(t["id"]) in missed_ids:
            continue
        td = date.fromisoformat(str(t["scheduled_date"]))
        if today <= td <= horizon_end:
            mins = int(t["estimated_minutes"])
            booked_before[td] += mins
            booked_after[td] += mins

    ordered, cyclic = _topological_sort(missed, all_by_id, goal_due)

    assigned_date: dict[str, date] = {}
    unscheduled_ids: set[str] = set()
    changes: list[dict] = []
    unscheduled: list[dict] = []

    for task in cyclic:
        tid = str(task["id"])
        unscheduled_ids.add(tid)
        gid = str(task["goal_id"])
        unscheduled.append({
            "task_id": tid,
            "title": task["title"],
            "goal_id": gid,
            "from_date": str(task["scheduled_date"]),
            "due_date": goal_due[gid].isoformat() if gid in goal_due else None,
            "estimated_minutes": int(task["estimated_minutes"]),
            "priority": task.get("priority", "medium"),
            "reason": "Dependency cycle detected; resolve task dependencies manually.",
        })

    for task in ordered:
        tid = str(task["id"])
        gid = str(task["goal_id"])
        mins = int(task["estimated_minutes"])
        priority = task.get("priority", "medium")
        from_date = date.fromisoformat(str(task["scheduled_date"]))
        due = goal_due.get(gid)

        if due is None:
            unscheduled_ids.add(tid)
            unscheduled.append({
                "task_id": tid,
                "title": task["title"],
                "goal_id": gid,
                "from_date": from_date.isoformat(),
                "due_date": None,
                "estimated_minutes": mins,
                "priority": priority,
                "reason": "Goal not found.",
            })
            continue

        earliest = today
        dep_id = str(task["depends_on_task_id"]) if task.get("depends_on_task_id") else None
        if dep_id and dep_id in all_by_id:
            dep = all_by_id[dep_id]
            if dep.get("status") == "pending":
                if dep_id in unscheduled_ids:
                    unscheduled_ids.add(tid)
                    unscheduled.append({
                        "task_id": tid,
                        "title": task["title"],
                        "goal_id": gid,
                        "from_date": from_date.isoformat(),
                        "due_date": due.isoformat(),
                        "estimated_minutes": mins,
                        "priority": priority,
                        "reason": f"Waiting on unscheduled prerequisite “{dep['title']}”.",
                    })
                    continue
                dep_date = assigned_date.get(dep_id) or date.fromisoformat(str(dep["scheduled_date"]))
                if dep_date > earliest:
                    earliest = dep_date

        latest = min(due, horizon_end)
        placed_day: date | None = None
        if earliest <= latest:
            cursor = earliest
            while cursor <= latest:
                cap = day_limit.get(cursor, 0)
                if cap - booked_after[cursor] >= mins:
                    placed_day = cursor
                    break
                cursor += timedelta(days=1)

        if placed_day is None:
            unscheduled_ids.add(tid)
            if due < today:
                why = f"Goal deadline ({due.isoformat()}) has already passed; update the deadline manually to reschedule."
            elif all(day_limit.get(today + timedelta(days=i), 0) == 0 for i in range((latest - today).days + 1)) if latest >= today else True:
                why = "No available minutes (zero availability or rest days) before the deadline."
            elif mins > daily_limit:
                why = f"Task ({mins} min) exceeds your daily limit ({daily_limit} min)."
            else:
                why = f"Not enough remaining capacity before {latest.isoformat()} without overloading a day."
            unscheduled.append({
                "task_id": tid,
                "title": task["title"],
                "goal_id": gid,
                "from_date": from_date.isoformat(),
                "due_date": due.isoformat(),
                "estimated_minutes": mins,
                "priority": priority,
                "reason": why,
            })
            continue

        assigned_date[tid] = placed_day
        booked_after[placed_day] += mins

        why_parts = [f"{priority.capitalize()} priority"]
        if dep_id and dep_id in all_by_id and all_by_id[dep_id].get("status") == "pending":
            why_parts.append(f"after “{all_by_id[dep_id]['title']}”")
        if placed_day == tomorrow and tomorrow_minutes is not None:
            why_parts.append(f"fits tomorrow's {tomorrow_minutes} min limit")
        else:
            why_parts.append(f"earliest slot within {day_limit[placed_day]} min/day limit")
        if reason.strip():
            why_parts.append(f"({reason.strip()[:80]})")

        changes.append({
            "task_id": tid,
            "title": task["title"],
            "goal_id": gid,
            "from_date": from_date.isoformat(),
            "to_date": placed_day.isoformat(),
            "estimated_minutes": mins,
            "priority": priority,
            "reason": ", ".join(why_parts),
        })

    affected_days = sorted({
        date.fromisoformat(c["to_date"]) for c in changes
    } | ({tomorrow} if tomorrow_minutes is not None else set()))
    day_capacity = [
        {
            "date": d.isoformat(),
            "booked_before": int(booked_before[d]),
            "booked_after": int(booked_after[d]),
            "limit": int(day_limit[d]),
            "added": int(booked_after[d] - booked_before[d]),
            "is_rest_day": d.weekday() in rest_days,
        }
        for d in affected_days
    ]

    return {
        "changes": changes,
        "unscheduled": unscheduled,
        "day_capacity": day_capacity,
        "snapshot_hash": compute_snapshot_hash(profile, goals, tasks),
        "horizon_days": horizon_days,
    }


def propose_energy_plan(
    profile: dict,
    goals: list[dict],
    tasks: list[dict],
    today: date,
    *,
    energy_level: str,
    available_minutes: int,
    horizon_days: int = 14,
) -> dict:
    """Energy-aware daily prioritization using the single deterministic scheduler.

    - Low energy: smaller / easier tasks first.
    - Medium energy: balanced priority & duration.
    - High energy: demanding / high-impact tasks first.
    - Respects dependencies, goal deadlines, rest days, and completed tasks.
    - Never drops tasks or modifies schedules before explicit approval.
    """
    level = energy_level if energy_level in ("low", "medium", "high") else "medium"
    budget = max(0, min(int(available_minutes), 720))
    horizon_days = max(2, min(int(horizon_days), 30))
    daily_limit = int(profile["daily_minutes"])
    rest_days = set(profile.get("rest_days") or [])
    horizon_end = today + timedelta(days=horizon_days - 1)
    tomorrow = today + timedelta(days=1)

    goal_due: dict[str, date] = {str(g["id"]): date.fromisoformat(str(g["due_date"])) for g in goals}
    all_by_id: dict[str, dict] = {str(t["id"]): t for t in tasks}
    today_pending = [
        t for t in tasks
        if t.get("status") == "pending" and date.fromisoformat(str(t["scheduled_date"])) == today
    ]
    today_ids = {str(t["id"]) for t in today_pending}

    def energy_key(task: dict):
        mins = int(task["estimated_minutes"])
        prio = PRIORITY_RANK.get(task.get("priority", "medium"), 1)
        due = goal_due.get(str(task["goal_id"]), date.max)
        if level == "low":
            return (mins, prio, due, str(task["id"]))
        if level == "high":
            return (prio, -mins, due, str(task["id"]))
        return (prio, due, mins, str(task["id"]))

    # Topological order respecting dependencies while using energy ranking among ready tasks.
    remaining = {str(t["id"]): t for t in today_pending}
    ordered: list[dict] = []
    placed: set[str] = set()
    cyclic: list[dict] = []
    while remaining:
        ready = []
        for tid, task in remaining.items():
            dep_id = str(task["depends_on_task_id"]) if task.get("depends_on_task_id") else None
            if not dep_id or dep_id not in today_ids or dep_id in placed:
                ready.append(task)
        if not ready:
            cyclic = sorted(remaining.values(), key=energy_key)
            break
        ready.sort(key=energy_key)
        chosen = ready[0]
        ordered.append(chosen)
        placed.add(str(chosen["id"]))
        del remaining[str(chosen["id"])]

    # Pre-booked capacity on future days (completed + other pending tasks).
    booked_before: Counter[date] = Counter()
    booked_after: Counter[date] = Counter()
    for t in tasks:
        td = date.fromisoformat(str(t["scheduled_date"]))
        mins = int(t["estimated_minutes"])
        if today <= td <= horizon_end:
            booked_before[td] += mins
            if str(t["id"]) not in today_ids:
                booked_after[td] += mins

    selected_today: list[dict] = []
    changes: list[dict] = []
    unscheduled: list[dict] = []
    assigned_date: dict[str, date] = {}
    unscheduled_ids: set[str] = set()
    deferred_ids: set[str] = set()

    for task in cyclic:
        tid = str(task["id"])
        unscheduled_ids.add(tid)
        gid = str(task["goal_id"])
        unscheduled.append({
            "task_id": tid,
            "title": task["title"],
            "goal_id": gid,
            "from_date": today.isoformat(),
            "due_date": goal_due[gid].isoformat() if gid in goal_due else None,
            "estimated_minutes": int(task["estimated_minutes"]),
            "priority": task.get("priority", "medium"),
            "reason": "Dependency cycle detected; resolve task dependencies manually.",
        })

    why_label = {
        "low": "smaller/easier task suited for low energy",
        "medium": "balanced priority & duration for medium energy",
        "high": "high-impact/demanding task suited for high energy",
    }[level]

    used_today = booked_after[today]
    for task in ordered:
        tid = str(task["id"])
        gid = str(task["goal_id"])
        mins = int(task["estimated_minutes"])
        priority = task.get("priority", "medium")
        due = goal_due.get(gid)
        dep_id = str(task["depends_on_task_id"]) if task.get("depends_on_task_id") else None

        dep_deferred = dep_id in deferred_ids or dep_id in unscheduled_ids
        if not dep_deferred and used_today + mins <= budget and today.weekday() not in rest_days:
            used_today += mins
            booked_after[today] = used_today
            assigned_date[tid] = today
            selected_today.append({
                "task_id": tid,
                "title": task["title"],
                "goal_id": gid,
                "estimated_minutes": mins,
                "priority": priority,
                "reason": f"Kept for today — {why_label} (fits {budget} min budget)",
            })
            continue

        if due is None:
            unscheduled_ids.add(tid)
            unscheduled.append({
                "task_id": tid, "title": task["title"], "goal_id": gid,
                "from_date": today.isoformat(), "due_date": None,
                "estimated_minutes": mins, "priority": priority,
                "reason": "Goal not found.",
            })
            continue

        if dep_id in unscheduled_ids:
            unscheduled_ids.add(tid)
            unscheduled.append({
                "task_id": tid, "title": task["title"], "goal_id": gid,
                "from_date": today.isoformat(), "due_date": due.isoformat(),
                "estimated_minutes": mins, "priority": priority,
                "reason": f"Waiting on unscheduled prerequisite “{all_by_id[dep_id]['title']}”.",
            })
            continue

        earliest = tomorrow
        if dep_id and dep_id in assigned_date and assigned_date[dep_id] > earliest:
            earliest = assigned_date[dep_id]
        latest = min(due, horizon_end)

        placed_day: date | None = None
        cursor = earliest
        while cursor <= latest:
            if cursor.weekday() not in rest_days and booked_after[cursor] + mins <= daily_limit:
                placed_day = cursor
                break
            cursor += timedelta(days=1)

        if placed_day is None:
            unscheduled_ids.add(tid)
            why = (
                f"Does not fit today's {budget} min budget or remaining capacity before deadline {due.isoformat()}."
            )
            unscheduled.append({
                "task_id": tid, "title": task["title"], "goal_id": gid,
                "from_date": today.isoformat(), "due_date": due.isoformat(),
                "estimated_minutes": mins, "priority": priority,
                "reason": why,
            })
            continue

        deferred_ids.add(tid)
        assigned_date[tid] = placed_day
        booked_after[placed_day] += mins
        reason_text = (
            f"Deferred after prerequisite"
            if dep_deferred else
            f"Deferred — exceeds today's {budget} min ({level} energy) budget"
        )
        changes.append({
            "task_id": tid,
            "title": task["title"],
            "goal_id": gid,
            "from_date": today.isoformat(),
            "to_date": placed_day.isoformat(),
            "estimated_minutes": mins,
            "priority": priority,
            "reason": f"{reason_text}; earliest slot within {daily_limit} min/day limit",
        })

    affected_days = sorted({today} | {date.fromisoformat(c["to_date"]) for c in changes})
    day_capacity = [
        {
            "date": d.isoformat(),
            "booked_before": int(booked_before[d]),
            "booked_after": int(booked_after[d]),
            "limit": int(budget if d == today else (0 if d.weekday() in rest_days else daily_limit)),
            "added": int(booked_after[d] - booked_before[d]),
            "is_rest_day": d.weekday() in rest_days,
        }
        for d in affected_days
    ]

    return {
        "energy_level": level,
        "available_minutes": budget,
        "selected_today": selected_today,
        "changes": changes,
        "unscheduled": unscheduled,
        "day_capacity": day_capacity,
        "snapshot_hash": compute_snapshot_hash(profile, goals, tasks),
        "horizon_days": horizon_days,
    }
