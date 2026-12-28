"""Day 4 P1 focus mode sessions: persisted timestamps, pause-excluded elapsed time, idempotent end."""
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .store import Store, verified_store


Database = Annotated[Store, Depends(verified_store)]
router = APIRouter(prefix="/focus")

FocusMode = Literal["focus", "break"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _compute_active_elapsed(row: dict, now: datetime) -> int:
    """Return total active seconds excluding paused time."""
    elapsed = int(row.get("elapsed_active_seconds") or 0)
    if row.get("status") == "running":
        resumed = _parse_ts(row.get("last_resumed_at")) or _parse_ts(row.get("started_at"))
        if resumed:
            delta = int(max(0, (now - resumed).total_seconds()))
            elapsed += delta
    return min(elapsed, 86400)


class StartFocusRequest(BaseModel):
    task_id: UUID | None = None
    mode: FocusMode = "focus"
    duration_minutes: int = Field(default=25, ge=1, le=180)


@router.get("/sessions")
async def list_focus_sessions(db: Database):
    rows = await db.rows("focus_sessions")
    rows.sort(key=lambda r: str(r.get("started_at", "")), reverse=True)
    return rows


@router.get("/active")
async def get_active_session(db: Database):
    rows = await db.rows("focus_sessions")
    active = [r for r in rows if r.get("status") in ("running", "paused")]
    if not active:
        return None
    active.sort(key=lambda r: str(r.get("started_at", "")), reverse=True)
    row = active[0]
    now = _now()
    return {
        **row,
        "computed_elapsed_seconds": _compute_active_elapsed(row, now),
    }


@router.post("/sessions", status_code=201)
async def start_focus_session(body: StartFocusRequest, db: Database):
    existing = await db.rows("focus_sessions")
    for row in existing:
        if row.get("status") in ("running", "paused"):
            raise HTTPException(409, "You already have an active focus session. End it before starting a new one.")

    task_title = ""
    task_id = None
    if body.task_id is not None:
        task_row = await db.one("tasks", id=f"eq.{body.task_id}")
        task_id = str(task_row["id"])
        task_title = str(task_row.get("title") or "")[:120]

    now = _now().isoformat()
    payload = {
        "owner": str(db.owner),
        "task_id": task_id,
        "task_title": task_title,
        "mode": body.mode,
        "status": "running",
        "target_seconds": body.duration_minutes * 60,
        "elapsed_active_seconds": 0,
        "started_at": now,
        "last_resumed_at": now,
        "paused_at": None,
        "ended_at": None,
    }
    created = (await db.send("POST", "focus_sessions", data=payload))[0]
    return {**created, "computed_elapsed_seconds": 0}


@router.post("/sessions/{session_id}/pause")
async def pause_focus_session(session_id: UUID, db: Database):
    row = await db.one("focus_sessions", id=f"eq.{session_id}")
    if row.get("status") == "paused":
        return {**row, "computed_elapsed_seconds": int(row.get("elapsed_active_seconds") or 0)}
    if row.get("status") != "running":
        raise HTTPException(409, "Only a running focus session can be paused.")
    now = _now()
    elapsed = _compute_active_elapsed(row, now)
    updated = await db.change(
        "focus_sessions",
        "PATCH",
        id=f"eq.{session_id}",
        data={
            "status": "paused",
            "elapsed_active_seconds": elapsed,
            "last_resumed_at": None,
            "paused_at": now.isoformat(),
        },
    )
    return {**updated, "computed_elapsed_seconds": elapsed}


@router.post("/sessions/{session_id}/resume")
async def resume_focus_session(session_id: UUID, db: Database):
    row = await db.one("focus_sessions", id=f"eq.{session_id}")
    if row.get("status") == "running":
        now = _now()
        return {**row, "computed_elapsed_seconds": _compute_active_elapsed(row, now)}
    if row.get("status") != "paused":
        raise HTTPException(409, "Only a paused focus session can be resumed.")
    now = _now().isoformat()
    updated = await db.change(
        "focus_sessions",
        "PATCH",
        id=f"eq.{session_id}",
        data={
            "status": "running",
            "last_resumed_at": now,
            "paused_at": None,
        },
    )
    return {**updated, "computed_elapsed_seconds": int(updated.get("elapsed_active_seconds") or 0)}


@router.post("/sessions/{session_id}/end")
async def end_focus_session(session_id: UUID, db: Database):
    row = await db.one("focus_sessions", id=f"eq.{session_id}")
    # Idempotent: ending an already completed/ended session returns it unchanged without duplicating.
    if row.get("status") in ("completed", "ended"):
        return {
            **row,
            "already_ended": True,
            "computed_elapsed_seconds": int(row.get("elapsed_active_seconds") or 0),
        }
    now = _now()
    elapsed = _compute_active_elapsed(row, now)
    final_status = "completed" if elapsed >= int(row.get("target_seconds") or 0) else "ended"
    updated = await db.change(
        "focus_sessions",
        "PATCH",
        id=f"eq.{session_id}",
        data={
            "status": final_status,
            "elapsed_active_seconds": elapsed,
            "last_resumed_at": None,
            "paused_at": None,
            "ended_at": now.isoformat(),
        },
    )
    return {
        **updated,
        "already_ended": False,
        "computed_elapsed_seconds": elapsed,
    }
