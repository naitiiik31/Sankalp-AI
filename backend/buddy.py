"""Accountability Buddy backend: hashed single-use invites, privacy controls, read-only dashboard,
two-consecutive-missed-day nudge detection, and access-controlled voice encouragement messages.
Zero Sarvam AI calls."""
import base64
import hashlib
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from .agent import user_today
from .store import Store, verified_store


Database = Annotated[Store, Depends(verified_store)]
router = APIRouter(prefix="/buddy")

INVITE_TTL_HOURS = 48
ALLOWED_AUDIO_MIMES = {
    "audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav", "audio/x-wav", "audio/aac",
}
MAX_AUDIO_BASE64_LEN = 700_000  # ~500 KB (~15-20s compressed audio)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.strip().encode()).hexdigest()


def _public_buddy_row(row: dict | None) -> dict | None:
    if not row:
        return None
    return {
        "id": row["id"],
        "owner_id": row["owner_id"],
        "buddy_user_id": row.get("buddy_user_id"),
        "invitation_status": row["invitation_status"],
        "expires_at": row["expires_at"],
        "accepted_at": row.get("accepted_at"),
        "revoked_at": row.get("revoked_at"),
        "created_at": row.get("created_at"),
    }


def _default_settings(owner_id: str) -> dict:
    return {
        "owner_id": owner_id,
        "share_today_tasks": False,
        "share_completion_status": False,
        "share_streak": False,
        "updated_at": None,
    }


def _check_two_consecutive_missed_days(tasks: list[dict], today: date) -> date | None:
    """Return trigger_date (yesterday) if the owner missed BOTH yesterday and the day before.

    A day counts as missed iff it is strictly before `today` (never future or today),
    had at least one scheduled task, and ZERO completed tasks on that day.
    """
    day_1 = today - timedelta(days=1)
    day_2 = today - timedelta(days=2)

    def is_missed(target_day: date) -> bool:
        ds = target_day.isoformat()
        scheduled = [t for t in tasks if str(t["scheduled_date"]) == ds]
        if not scheduled:
            return False
        return all(t.get("status") != "completed" for t in scheduled)

    if is_missed(day_1) and is_missed(day_2):
        return day_1
    return None


class ShareSettingsRequest(BaseModel):
    share_today_tasks: bool = False
    share_completion_status: bool = False
    share_streak: bool = False


class AcceptInviteRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)


class VoiceMessageRequest(BaseModel):
    recipient_id: UUID
    nudge_id: UUID | None = None
    audio_mime: str = Field(max_length=40)
    audio_data: str = Field(min_length=1, max_length=MAX_AUDIO_BASE64_LEN)
    duration_seconds: int = Field(default=0, ge=0, le=30)


class TextMessageRequest(BaseModel):
    recipient_id: UUID
    message_text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


async def _has_active_link(db: Store, owner_id: str, buddy_user_id: str) -> bool:
    links = await db.send("GET", "accountability_buddies", params={
        "owner_id": f"eq.{owner_id}",
        "buddy_user_id": f"eq.{buddy_user_id}",
        "invitation_status": "eq.accepted",
    })
    return bool(links)


async def _has_bidirectional_active_link(db: Store, user_a: str, user_b: str) -> bool:
    """True if an accepted buddy link exists in either direction (owner->buddy or buddy->owner)."""
    if user_a == user_b:
        return False
    return (
        await _has_active_link(db, user_a, user_b)
        or await _has_active_link(db, user_b, user_a)
    )


@router.get("")
async def get_buddy_overview(db: Database):
    """Owner's buddy status (never exposes token hash), privacy settings & active buddy's voice messages."""
    buddy_rows = await db.send("GET", "accountability_buddies", params={
        "owner_id": f"eq.{db.owner}", "order": "created_at.desc", "limit": 10,
    })
    current = next(
        (r for r in buddy_rows if r.get("invitation_status") in ("pending", "accepted")),
        buddy_rows[0] if buddy_rows else None,
    )
    settings_rows = await db.send("GET", "buddy_share_settings", params={"owner_id": f"eq.{db.owner}"})
    settings = settings_rows[0] if settings_rows else _default_settings(str(db.owner))

    # Only surface voice messages from the currently accepted buddy; hide immediately after revocation.
    received: list[dict] = []
    if current and current.get("invitation_status") == "accepted" and current.get("buddy_user_id"):
        received = await db.send("GET", "buddy_voice_messages", params={
            "recipient_id": f"eq.{db.owner}",
            "sender_id": f"eq.{current['buddy_user_id']}",
            "select": "id,nudge_id,sender_id,recipient_id,audio_mime,duration_seconds,delivery_status,created_at",
            "order": "created_at.desc",
            "limit": 20,
        })

    return {
        "buddy": _public_buddy_row(current),
        "settings": settings,
        "received_messages": received,
    }


@router.post("/invite", status_code=201)
async def create_buddy_invite(db: Database):
    """Generate a single-use, expiring, cryptographically random invite token (hash stored only)."""
    existing = await db.send("GET", "accountability_buddies", params={
        "owner_id": f"eq.{db.owner}",
        "invitation_status": "in.(pending,accepted)",
    })
    for row in existing:
        if row.get("invitation_status") == "accepted":
            raise HTTPException(409, "You already have an active accountability buddy. Remove them first to invite someone new.")
        if row.get("invitation_status") == "pending":
            # Revoke previous pending invite so only one active invite exists.
            await db.send(
                "PATCH",
                "accountability_buddies",
                params={"id": f"eq.{row['id']}", "owner_id": f"eq.{db.owner}"},
                data={
                    "invitation_status": "revoked",
                    "invitation_token_hash": None,
                    "revoked_at": datetime.now(timezone.utc).isoformat(),
                },
            )

    raw_token = secrets.token_urlsafe(32)
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=INVITE_TTL_HOURS)).isoformat()
    created = (await db.send("POST", "accountability_buddies", data={
        "owner_id": str(db.owner),
        "invitation_token_hash": hash_token(raw_token),
        "invitation_status": "pending",
        "expires_at": expires_at,
    }))[0]

    return {
        "buddy": _public_buddy_row(created),
        "invite_token": raw_token,
        "invite_path": f"/buddy/invite/{raw_token}",
        "expires_at": expires_at,
    }


@router.post("/revoke")
async def revoke_buddy(db: Database):
    """Immediately revoke pending invite or disconnect accepted buddy."""
    rows = await db.send("GET", "accountability_buddies", params={
        "owner_id": f"eq.{db.owner}",
        "invitation_status": "in.(pending,accepted)",
    })
    if not rows:
        raise HTTPException(404, "No active buddy or pending invitation found.")
    now = datetime.now(timezone.utc).isoformat()
    for row in rows:
        await db.send(
            "PATCH",
            "accountability_buddies",
            params={"id": f"eq.{row['id']}", "owner_id": f"eq.{db.owner}"},
            data={
                "invitation_status": "revoked",
                "invitation_token_hash": None,
                "buddy_user_id": None,
                "revoked_at": now,
            },
        )
    return {"status": "revoked"}


@router.get("/settings")
async def get_share_settings(db: Database):
    rows = await db.send("GET", "buddy_share_settings", params={"owner_id": f"eq.{db.owner}"})
    return rows[0] if rows else _default_settings(str(db.owner))


@router.put("/settings")
async def update_share_settings(body: ShareSettingsRequest, db: Database):
    payload = {
        "owner_id": str(db.owner),
        **body.model_dump(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    rows = await db.send(
        "POST",
        "buddy_share_settings",
        data=payload,
        prefer="resolution=merge-duplicates,return=representation",
    )
    return rows[0]


@router.post("/accept")
async def accept_invitation(body: AcceptInviteRequest, db: Database):
    """Validate and accept a single-use hashed invitation token via security definer RPC."""
    try:
        return await db.send("POST", "rpc/accept_buddy_invitation", data={"raw_token": body.token.strip()})
    except HTTPException as exc:
        if exc.status_code == 409:
            raise HTTPException(409, "This invitation is invalid, expired, already used, or belongs to you.") from None
        raise


@router.get("/connections")
async def list_buddy_connections(db: Database):
    """List accepted owners for whom the current user is the accountability buddy."""
    rows = await db.send("GET", "accountability_buddies", params={
        "buddy_user_id": f"eq.{db.owner}",
        "invitation_status": "eq.accepted",
        "order": "accepted_at.desc",
    })
    return [_public_buddy_row(r) for r in rows]


@router.get("/dashboard/{owner_id}")
async def get_shared_dashboard(owner_id: UUID, db: Database):
    """Strict read-only buddy dashboard exposing only owner-approved fields."""
    return await db.send("POST", "rpc/get_buddy_dashboard", data={"target_owner": str(owner_id)})


@router.post("/nudges/evaluate")
async def evaluate_missed_day_nudge(db: Database):
    """Owner-side missed-day detector: creates at most one pending nudge when 2 consecutive days are missed."""
    links = await db.send("GET", "accountability_buddies", params={
        "owner_id": f"eq.{db.owner}",
        "invitation_status": "eq.accepted",
    })
    if not links:
        return {"created": False, "reason": "no_active_buddy"}
    buddy_user_id = links[0]["buddy_user_id"]

    settings_rows = await db.send("GET", "buddy_share_settings", params={"owner_id": f"eq.{db.owner}"})
    settings = settings_rows[0] if settings_rows else _default_settings(str(db.owner))
    if not (
        settings.get("share_today_tasks") or settings.get("share_completion_status") or settings.get("share_streak")
    ):
        return {"created": False, "reason": "sharing_disabled"}

    profiles = await db.rows("profiles")
    profile = profiles[0] if profiles else {}
    today = user_today(profile)
    tasks = await db.rows("tasks")
    trigger_date = _check_two_consecutive_missed_days(tasks, today)
    if not trigger_date:
        return {"created": False, "reason": "no_two_consecutive_missed_days"}

    existing = await db.send("GET", "buddy_nudges", params={
        "owner_id": f"eq.{db.owner}",
        "trigger_date": f"eq.{trigger_date.isoformat()}",
    })
    if existing:
        return {"created": False, "reason": "already_exists", "nudge": existing[0]}

    created = (await db.send("POST", "buddy_nudges", data={
        "owner_id": str(db.owner),
        "buddy_user_id": buddy_user_id,
        "trigger_date": trigger_date.isoformat(),
        "status": "pending",
    }))[0]
    return {"created": True, "nudge": created}


@router.get("/nudges")
async def list_nudges(db: Database):
    rows = await db.send("GET", "buddy_nudges", params={
        "or": f"(owner_id.eq.{db.owner},buddy_user_id.eq.{db.owner})",
        "order": "created_at.desc",
        "limit": 30,
    })
    active = []
    for row in rows:
        if await _has_active_link(db, str(row["owner_id"]), str(row["buddy_user_id"])):
            active.append(row)
    return active


@router.post("/nudges/{nudge_id}/dismiss")
async def dismiss_nudge(nudge_id: UUID, db: Database):
    existing = await db.send("GET", "buddy_nudges", params={
        "id": f"eq.{nudge_id}",
        "buddy_user_id": f"eq.{db.owner}",
    })
    if not existing:
        raise HTTPException(404, "Nudge not found.")
    if not await _has_active_link(db, str(existing[0]["owner_id"]), str(db.owner)):
        raise HTTPException(403, "This accountability connection has been revoked.")
    rows = await db.send("PATCH", "buddy_nudges", params={
        "id": f"eq.{nudge_id}",
        "buddy_user_id": f"eq.{db.owner}",
    }, data={"status": "dismissed"})
    return rows[0]


@router.post("/messages", status_code=201)
async def send_voice_message(body: VoiceMessageRequest, db: Database):
    """Buddy uploads a short recorded voice encouragement message (no Sarvam AI calls)."""
    mime = body.audio_mime.split(";")[0].strip().lower()
    if mime not in ALLOWED_AUDIO_MIMES:
        raise HTTPException(415, "Unsupported audio format.")
    try:
        decoded = base64.b64decode(body.audio_data, validate=True)
        if not decoded:
            raise ValueError("Empty audio")
    except ValueError:
        raise HTTPException(422, "Invalid audio payload.") from None

    # Verify active accepted buddy link before storing audio.
    links = await db.send("GET", "accountability_buddies", params={
        "owner_id": f"eq.{body.recipient_id}",
        "buddy_user_id": f"eq.{db.owner}",
        "invitation_status": "eq.accepted",
    })
    if not links:
        raise HTTPException(403, "You are not connected as this user's accountability buddy.")

    created = (await db.send("POST", "buddy_voice_messages", data={
        "nudge_id": str(body.nudge_id) if body.nudge_id else None,
        "sender_id": str(db.owner),
        "recipient_id": str(body.recipient_id),
        "audio_mime": mime,
        "audio_data": body.audio_data,
        "duration_seconds": body.duration_seconds,
        "delivery_status": "sent",
    }))[0]

    if body.nudge_id:
        await db.send("PATCH", "buddy_nudges", params={
            "id": f"eq.{body.nudge_id}",
            "buddy_user_id": f"eq.{db.owner}",
        }, data={"status": "sent"})

    return {
        "id": created["id"],
        "nudge_id": created.get("nudge_id"),
        "sender_id": created["sender_id"],
        "recipient_id": created["recipient_id"],
        "audio_mime": created["audio_mime"],
        "duration_seconds": created["duration_seconds"],
        "delivery_status": created["delivery_status"],
        "created_at": created["created_at"],
    }


@router.get("/messages")
async def list_voice_messages(db: Database):
    rows = await db.send("GET", "buddy_voice_messages", params={
        "or": f"(sender_id.eq.{db.owner},recipient_id.eq.{db.owner})",
        "select": "id,nudge_id,sender_id,recipient_id,audio_mime,duration_seconds,delivery_status,created_at",
        "order": "created_at.desc",
        "limit": 30,
    })
    active = []
    for row in rows:
        if await _has_active_link(db, str(row["recipient_id"]), str(row["sender_id"])):
            active.append(row)
    return active


@router.get("/messages/{message_id}/audio")
async def get_voice_message_audio(message_id: UUID, db: Database):
    rows = await db.send("GET", "buddy_voice_messages", params={
        "id": f"eq.{message_id}",
        "or": f"(sender_id.eq.{db.owner},recipient_id.eq.{db.owner})",
    })
    if not rows:
        raise HTTPException(404, "Voice message not found.")
    row = rows[0]
    if not await _has_active_link(db, str(row["recipient_id"]), str(row["sender_id"])):
        raise HTTPException(403, "This accountability connection has been revoked.")
    if str(row["recipient_id"]) == str(db.owner) and row.get("delivery_status") == "sent":
        await db.send("PATCH", "buddy_voice_messages", params={
            "id": f"eq.{message_id}",
            "recipient_id": f"eq.{db.owner}",
        }, data={"delivery_status": "played"})
    return {
        "id": row["id"],
        "audio_mime": row["audio_mime"],
        "audio_data": row["audio_data"],
        "duration_seconds": row["duration_seconds"],
    }


@router.post("/chat", status_code=201)
async def send_text_message(body: TextMessageRequest, db: Database):
    """Send a two-way text message to an actively connected accountability buddy."""
    recipient_id = str(body.recipient_id)
    sender_id = str(db.owner)
    if recipient_id == sender_id:
        raise HTTPException(422, "You cannot send a message to yourself.")
    if not await _has_bidirectional_active_link(db, sender_id, recipient_id):
        raise HTTPException(403, "You are not actively connected to this accountability buddy.")

    created = (await db.send("POST", "buddy_text_messages", data={
        "sender_id": sender_id,
        "recipient_id": recipient_id,
        "message_text": body.message_text,
    }))[0]
    return {
        "id": created["id"],
        "sender_id": created["sender_id"],
        "recipient_id": created["recipient_id"],
        "message_text": created["message_text"],
        "created_at": created["created_at"],
    }


@router.get("/chat/{peer_id}")
async def list_text_messages(peer_id: UUID, db: Database):
    """Retrieve text conversation history with an actively connected accountability buddy."""
    me = str(db.owner)
    peer = str(peer_id)
    if not await _has_bidirectional_active_link(db, me, peer):
        raise HTTPException(403, "You are not actively connected to this accountability buddy.")

    rows = await db.send("GET", "buddy_text_messages", params={
        "or": f"(and(sender_id.eq.{me},recipient_id.eq.{peer}),and(sender_id.eq.{peer},recipient_id.eq.{me}))",
        "select": "id,sender_id,recipient_id,message_text,created_at",
        "order": "created_at.asc",
        "limit": 100,
    })
    return rows
