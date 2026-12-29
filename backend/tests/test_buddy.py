"""Accountability Buddy acceptance tests (mocked DB & auth; zero Sarvam API calls)."""
import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.buddy import hash_token
from backend.main import app

OWNER = "6f1c2f1e-2d0a-4b5e-9d55-1b9a6e0c1a01"
BUDDY = "9b2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e02"
STRANGER = "3c4d5e6f-7a8b-4c9d-8e0f-1a2b3c4d5e03"
GOAL_1 = "11111111-1111-4111-8111-111111111111"
AUDIO_B64 = base64.b64encode(b"RIFF fake voice note").decode()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "public-fixture")
    monkeypatch.setenv("SARVAM_API_KEY", "")  # verify zero Sarvam dependency!

    today = datetime.now(timezone.utc).date()
    db = {
        "profiles": [{"owner": OWNER, "name": "Asha", "language": "English", "timezone": "UTC",
                      "daily_minutes": 60, "rest_days": []}],
        "goals": [{"id": GOAL_1, "owner": OWNER, "title": "Private Goal", "description": "Secret notes",
                   "start_date": (today - timedelta(days=5)).isoformat(),
                   "due_date": (today + timedelta(days=10)).isoformat(),
                   "daily_minutes": 60, "priority": "high", "status": "active"}],
        "tasks": [
            {"id": "t-today", "owner": OWNER, "goal_id": GOAL_1, "title": "Today DSA",
             "scheduled_date": today.isoformat(), "estimated_minutes": 30, "priority": "high", "status": "completed"},
            {"id": "bbbb1111-1111-4111-8111-111111111111", "owner": OWNER, "goal_id": GOAL_1, "title": "Yesterday task",
             "scheduled_date": (today - timedelta(days=1)).isoformat(), "estimated_minutes": 30, "priority": "medium", "status": "pending"},
            {"id": "t-m2", "owner": OWNER, "goal_id": GOAL_1, "title": "Two days ago task",
             "scheduled_date": (today - timedelta(days=2)).isoformat(), "estimated_minutes": 30, "priority": "medium", "status": "pending"},
            {"id": "t-future", "owner": OWNER, "goal_id": GOAL_1, "title": "Future task",
             "scheduled_date": (today + timedelta(days=2)).isoformat(), "estimated_minutes": 30, "priority": "low", "status": "pending"},
        ],
        "accountability_buddies": [],
        "buddy_share_settings": [],
        "buddy_nudges": [],
        "buddy_voice_messages": [],
        "buddy_text_messages": [],
    }

    def match(row, params):
        for k, v in params.items():
            if k in ("order", "limit", "offset", "select"):
                continue
            if k == "or":
                inner = v.strip("()")
                # Handle nested and(a.eq.x,b.eq.y),and(c.eq.z,d.eq.w)
                if "and(" in inner:
                    groups = []
                    depth = 0
                    buf = ""
                    for ch in inner:
                        if ch == "(":
                            depth += 1
                        elif ch == ")":
                            depth -= 1
                        if ch == "," and depth == 0:
                            groups.append(buf)
                            buf = ""
                        else:
                            buf += ch
                    if buf:
                        groups.append(buf)
                    ok = False
                    for grp in groups:
                        g_inner = grp.removeprefix("and(").removesuffix(")")
                        conds = g_inner.split(",")
                        if all(
                            str(row.get(col)) == val
                            for col, op, val in (c.split(".", 2) for c in conds)
                            if op == "eq"
                        ):
                            ok = True
                    if not ok:
                        return False
                    continue
                parts = inner.split(",")
                ok = False
                for part in parts:
                    col, op, val = part.split(".", 2)
                    if op == "eq" and str(row.get(col)) == val:
                        ok = True
                if not ok:
                    return False
                continue
            if v.startswith("eq.") and str(row.get(k)) != v[3:]:
                return False
            if v.startswith("in.(") and v.endswith(")"):
                allowed = set(v[4:-1].split(","))
                if str(row.get(k)) not in allowed:
                    return False
        return True

    def caller_for(request):
        auth_hdr = request.headers.get("Authorization", "")
        if auth_hdr == "Bearer buddy":
            return BUDDY
        if auth_hdr == "Bearer stranger":
            return STRANGER
        return OWNER

    def upstream(request: httpx.Request):
        path = request.url.path
        caller = caller_for(request)
        if path == "/auth/v1/user":
            return httpx.Response(200, json={"id": caller})

        if path == "/rest/v1/rpc/accept_buddy_invitation":
            raw_token = json.loads(request.content)["raw_token"]
            th = hashlib.sha256(raw_token.strip().encode()).hexdigest()
            invite = next((r for r in db["accountability_buddies"] if r.get("invitation_token_hash") == th), None)
            if not invite:
                return httpx.Response(404, json={"code": "PT404", "message": "Invalid token"})
            if invite["invitation_status"] != "pending":
                return httpx.Response(409, json={"code": "PT409"})
            if datetime.fromisoformat(invite["expires_at"]) <= datetime.now(timezone.utc):
                invite["invitation_status"] = "revoked"
                invite["invitation_token_hash"] = None
                return httpx.Response(409, json={"code": "PT409"})
            if invite["owner_id"] == caller:
                return httpx.Response(409, json={"code": "PT409"})
            invite["buddy_user_id"] = caller
            invite["invitation_status"] = "accepted"
            invite["invitation_token_hash"] = None
            invite["accepted_at"] = datetime.now(timezone.utc).isoformat()
            return httpx.Response(200, json={
                "id": invite["id"], "owner_id": invite["owner_id"],
                "invitation_status": "accepted", "accepted_at": invite["accepted_at"],
            })

        if path == "/rest/v1/rpc/get_buddy_dashboard":
            target_owner = json.loads(request.content)["target_owner"]
            link = next((
                r for r in db["accountability_buddies"]
                if r["owner_id"] == target_owner and r.get("buddy_user_id") == caller and r["invitation_status"] == "accepted"
            ), None)
            if not link:
                return httpx.Response(403, json={"code": "PT403"})
            s = next((r for r in db["buddy_share_settings"] if r["owner_id"] == target_owner), {
                "share_today_tasks": False, "share_completion_status": False, "share_streak": False,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            })
            today_rows = [t for t in db["tasks"] if t["owner"] == target_owner and t["scheduled_date"] == today.isoformat()]
            tasks_json = []
            if s["share_today_tasks"]:
                tasks_json = [
                    ({"title": t["title"], "estimated_minutes": t["estimated_minutes"], "priority": t["priority"], "status": t["status"]}
                     if s["share_completion_status"]
                     else {"title": t["title"], "estimated_minutes": t["estimated_minutes"], "priority": t["priority"]})
                    for t in today_rows
                ]
            comp = (
                {"completed": sum(1 for t in today_rows if t["status"] == "completed"), "total": len(today_rows)}
                if s["share_completion_status"] else None
            )
            streak = 1 if s["share_streak"] else None
            return httpx.Response(200, json={
                "owner_id": target_owner, "owner_name": "Asha",
                "share_today_tasks": s["share_today_tasks"],
                "share_completion_status": s["share_completion_status"],
                "share_streak": s["share_streak"],
                "today_tasks": tasks_json,
                "completion_summary": comp,
                "streak_days": streak,
                "last_updated_at": s["updated_at"],
            })

        if path.startswith("/rest/v1/"):
            table = path.rsplit("/", 1)[-1]
            rows = db.get(table, [])
            params = dict(request.url.params)
            if request.method == "GET":
                return httpx.Response(200, json=[r for r in rows if match(r, params)])
            if request.method == "POST":
                payload = json.loads(request.content)
                prefer = request.headers.get("Prefer", "")
                if "merge-duplicates" in prefer and table == "buddy_share_settings":
                    existing = next((r for r in rows if r["owner_id"] == payload["owner_id"]), None)
                    if existing:
                        existing.update(payload)
                        return httpx.Response(200, json=[existing])
                row = {"id": str(uuid4()), **payload, "created_at": datetime.now(timezone.utc).isoformat()}
                rows.append(row)
                return httpx.Response(201, json=[row])
            if request.method == "PATCH":
                payload = json.loads(request.content)
                updated = []
                for r in rows:
                    if match(r, params):
                        r.update(payload)
                        updated.append(r)
                return httpx.Response(200, json=updated)
        return httpx.Response(404)

    with TestClient(app) as client:
        upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        app.state.http = upstream_client
        client.headers["Authorization"] = "Bearer owner"
        yield client, db
        client.portal.call(upstream_client.aclose)


def test_buddy_routes_require_auth(env):
    client, _ = env
    h = {"Authorization": ""}
    assert client.get("/buddy", headers=h).status_code == 401
    assert client.post("/buddy/invite", headers=h).status_code == 401
    assert client.post("/buddy/accept", json={"token": "x" * 24}, headers=h).status_code == 401
    assert client.get(f"/buddy/dashboard/{OWNER}", headers=h).status_code == 401


def test_invite_security_accept_privacy_revoke_and_unauthorized_access(env):
    client, db = env
    owner_h = {"Authorization": "Bearer owner"}
    buddy_h = {"Authorization": "Bearer buddy"}
    stranger_h = {"Authorization": "Bearer stranger"}

    # 1. Owner generates invite; only SHA-256 hash stored, never returned by GET /buddy
    inv = client.post("/buddy/invite", headers=owner_h)
    assert inv.status_code == 201
    token = inv.json()["invite_token"]
    assert db["accountability_buddies"][0]["invitation_token_hash"] == hash_token(token)
    assert "invitation_token_hash" not in json.dumps(client.get("/buddy", headers=owner_h).json())

    # 2. Invalid token rejected; self-invite rejected
    assert client.post("/buddy/accept", json={"token": "bad-" * 8}, headers=buddy_h).status_code == 404
    assert client.post("/buddy/accept", json={"token": token}, headers=owner_h).status_code == 409

    # 3. Buddy accepts valid token; single-use enforced on repeat
    acc = client.post("/buddy/accept", json={"token": token}, headers=buddy_h)
    assert acc.status_code == 200 and acc.json()["invitation_status"] == "accepted"
    assert db["accountability_buddies"][0]["invitation_token_hash"] is None
    assert client.post("/buddy/accept", json={"token": token}, headers=buddy_h).status_code == 404

    # 4. Defaults: all sharing disabled -> buddy sees empty shared dashboard
    dash0 = client.get(f"/buddy/dashboard/{OWNER}", headers=buddy_h).json()
    assert dash0["today_tasks"] == [] and dash0["completion_summary"] is None and dash0["streak_days"] is None
    assert "Secret notes" not in json.dumps(dash0)

    # 5. Unauthorized stranger cannot read buddy dashboard
    assert client.get(f"/buddy/dashboard/{OWNER}", headers=stranger_h).status_code == 403

    # 6. Buddy cannot modify owner's task
    assert client.put("/tasks/bbbb1111-1111-4111-8111-111111111111", json={
        "goal_id": GOAL_1, "title": "Hack", "scheduled_date": "2026-12-28",
        "estimated_minutes": 10, "priority": "low", "status": "completed",
    }, headers=buddy_h).status_code == 404

    # 7. Owner enables today tasks only (status still hidden!)
    client.put("/buddy/settings", json={
        "share_today_tasks": True, "share_completion_status": False, "share_streak": False,
    }, headers=owner_h)
    dash1 = client.get(f"/buddy/dashboard/{OWNER}", headers=buddy_h).json()
    assert len(dash1["today_tasks"]) == 1 and "status" not in dash1["today_tasks"][0]
    assert dash1["completion_summary"] is None and dash1["streak_days"] is None
    assert "paused" not in dash1

    # 8. Owner enables completion status & streak -> buddy immediately sees them
    client.put("/buddy/settings", json={
        "share_today_tasks": True, "share_completion_status": True, "share_streak": True,
    }, headers=owner_h)
    dash2 = client.get(f"/buddy/dashboard/{OWNER}", headers=buddy_h).json()
    assert dash2["completion_summary"] == {"completed": 1, "total": 1}
    assert dash2["streak_days"] == 1

    # 8b. Disable streak only -> tasks and completion remain visible
    client.put("/buddy/settings", json={
        "share_today_tasks": True, "share_completion_status": True, "share_streak": False,
    }, headers=owner_h)
    dash2b = client.get(f"/buddy/dashboard/{OWNER}", headers=buddy_h).json()
    assert len(dash2b["today_tasks"]) == 1 and dash2b["completion_summary"] == {"completed": 1, "total": 1}
    assert dash2b["streak_days"] is None

    # 9. Disabling all permissions hides all dashboard info immediately
    client.put("/buddy/settings", json={
        "share_today_tasks": False, "share_completion_status": False, "share_streak": False,
    }, headers=owner_h)
    dash3 = client.get(f"/buddy/dashboard/{OWNER}", headers=buddy_h).json()
    assert dash3["today_tasks"] == [] and dash3["completion_summary"] is None and dash3["streak_days"] is None

    # 9b. Voice encouragement remains available to accepted buddy even when all 3 sharing flags are false
    voice_ok = client.post("/buddy/messages", json={
        "recipient_id": OWNER, "audio_mime": "audio/webm", "audio_data": AUDIO_B64, "duration_seconds": 3,
    }, headers=buddy_h)
    assert voice_ok.status_code == 201

    # 10. Revoke access -> buddy immediately loses dashboard AND voice messaging access
    assert client.post("/buddy/revoke", headers=owner_h).status_code == 200
    assert client.get(f"/buddy/dashboard/{OWNER}", headers=buddy_h).status_code == 403
    assert client.post("/buddy/messages", json={
        "recipient_id": OWNER, "audio_mime": "audio/webm", "audio_data": AUDIO_B64, "duration_seconds": 3,
    }, headers=buddy_h).status_code == 403


def test_expired_invite_is_rejected(env):
    client, db = env
    inv = client.post("/buddy/invite").json()
    db["accountability_buddies"][0]["expires_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    res = client.post("/buddy/accept", json={"token": inv["invite_token"]}, headers={"Authorization": "Bearer buddy"})
    assert res.status_code == 409


def test_two_consecutive_missed_days_nudge_and_voice_message_flow(env):
    client, db = env
    owner_h = {"Authorization": "Bearer owner"}
    buddy_h = {"Authorization": "Bearer buddy"}
    stranger_h = {"Authorization": "Bearer stranger"}

    inv = client.post("/buddy/invite", headers=owner_h).json()
    client.post("/buddy/accept", json={"token": inv["invite_token"]}, headers=buddy_h)

    # Sharing disabled -> does NOT trigger nudge
    assert client.post("/buddy/nudges/evaluate", headers=owner_h).json()["created"] is False

    # Enable sharing -> 2 consecutive missed days (yesterday & day before) creates exactly ONE pending nudge
    client.put("/buddy/settings", json={
        "share_today_tasks": True, "share_completion_status": True, "share_streak": True,
    }, headers=owner_h)
    ev1 = client.post("/buddy/nudges/evaluate", headers=owner_h).json()
    assert ev1["created"] is True and ev1["nudge"]["status"] == "pending"
    nudge_id = ev1["nudge"]["id"]

    # Repeat evaluation does NOT duplicate nudge
    ev2 = client.post("/buddy/nudges/evaluate", headers=owner_h).json()
    assert ev2["created"] is False and ev2["reason"] == "already_exists"
    assert len(db["buddy_nudges"]) == 1

    # Stranger cannot send voice message to owner
    assert client.post("/buddy/messages", json={
        "recipient_id": OWNER, "audio_mime": "audio/webm", "audio_data": AUDIO_B64, "duration_seconds": 5,
    }, headers=stranger_h).status_code == 403

    # Buddy sends voice encouragement linked to nudge
    msg = client.post("/buddy/messages", json={
        "recipient_id": OWNER, "nudge_id": nudge_id, "audio_mime": "audio/webm", "audio_data": AUDIO_B64, "duration_seconds": 5,
    }, headers=buddy_h)
    assert msg.status_code == 201 and msg.json()["delivery_status"] == "sent"
    mid = msg.json()["id"]
    assert db["buddy_nudges"][0]["status"] == "sent"

    # Stranger cannot fetch audio
    assert client.get(f"/buddy/messages/{mid}/audio", headers=stranger_h).status_code == 404

    # Owner fetches & plays audio -> delivery_status becomes 'played'
    audio = client.get(f"/buddy/messages/{mid}/audio", headers=owner_h)
    assert audio.status_code == 200 and audio.json()["audio_data"] == AUDIO_B64
    assert db["buddy_voice_messages"][0]["delivery_status"] == "played"


def test_revocation_immediately_blocks_messages_audio_nudges_and_allows_reinvite(env):
    client, db = env
    owner_h = {"Authorization": "Bearer owner"}
    buddy_h = {"Authorization": "Bearer buddy"}

    # Connect & create nudge + voice message
    inv1 = client.post("/buddy/invite", headers=owner_h).json()
    client.post("/buddy/accept", json={"token": inv1["invite_token"]}, headers=buddy_h)
    client.put("/buddy/settings", json={
        "share_today_tasks": True, "share_completion_status": True, "share_streak": True,
    }, headers=owner_h)
    nudge = client.post("/buddy/nudges/evaluate", headers=owner_h).json()["nudge"]
    msg = client.post("/buddy/messages", json={
        "recipient_id": OWNER, "nudge_id": nudge["id"],
        "audio_mime": "audio/webm", "audio_data": AUDIO_B64, "duration_seconds": 4,
    }, headers=buddy_h).json()

    # Revoke
    assert client.post("/buddy/revoke", headers=owner_h).status_code == 200

    # Owner's overview immediately hides received voice messages
    ov = client.get("/buddy", headers=owner_h).json()
    assert ov["received_messages"] == []

    # Former buddy immediately loses dashboard, messages, audio, nudges, and cannot send
    assert client.get(f"/buddy/dashboard/{OWNER}", headers=buddy_h).status_code == 403
    assert client.get("/buddy/messages", headers=buddy_h).json() == []
    assert client.get(f"/buddy/messages/{msg['id']}/audio", headers=buddy_h).status_code == 403
    assert client.get("/buddy/nudges", headers=buddy_h).json() == []
    assert client.post(f"/buddy/nudges/{nudge['id']}/dismiss", headers=buddy_h).status_code == 403
    assert client.post("/buddy/messages", json={
        "recipient_id": OWNER, "audio_mime": "audio/webm", "audio_data": AUDIO_B64, "duration_seconds": 4,
    }, headers=buddy_h).status_code == 403

    # Old invite token cannot reconnect
    assert client.post("/buddy/accept", json={"token": inv1["invite_token"]}, headers=buddy_h).status_code == 404

    # Owner can invite a new buddy afterward, and existing goals/tasks remain intact
    inv2 = client.post("/buddy/invite", headers=owner_h)
    assert inv2.status_code == 201 and inv2.json()["invite_token"] != inv1["invite_token"]
    assert len(db["goals"]) == 1 and len(db["tasks"]) == 4


def test_buddy_text_chat_security_validation_and_revocation(env):
    client, db = env
    owner_h = {"Authorization": "Bearer owner"}
    buddy_h = {"Authorization": "Bearer buddy"}
    stranger_h = {"Authorization": "Bearer stranger"}
    no_auth = {"Authorization": ""}

    # Unauthenticated access rejected
    assert client.get(f"/buddy/chat/{BUDDY}", headers=no_auth).status_code == 401
    assert client.post("/buddy/chat", json={"recipient_id": BUDDY, "message_text": "Hi"}, headers=no_auth).status_code == 401

    # Unaccepted buddy cannot send or read text chat
    assert client.post("/buddy/chat", json={"recipient_id": OWNER, "message_text": "Hi"}, headers=buddy_h).status_code == 403
    assert client.get(f"/buddy/chat/{OWNER}", headers=buddy_h).status_code == 403

    # Create & accept invitation
    inv = client.post("/buddy/invite", headers=owner_h).json()
    client.post("/buddy/accept", json={"token": inv["invite_token"]}, headers=buddy_h)

    # Validation: empty, whitespace-only, >1000 chars, self-message
    assert client.post("/buddy/chat", json={"recipient_id": BUDDY, "message_text": ""}, headers=owner_h).status_code == 422
    assert client.post("/buddy/chat", json={"recipient_id": BUDDY, "message_text": "   "}, headers=owner_h).status_code == 422
    assert client.post("/buddy/chat", json={"recipient_id": BUDDY, "message_text": "a" * 1001}, headers=owner_h).status_code == 422
    assert client.post("/buddy/chat", json={"recipient_id": OWNER, "message_text": "Self"}, headers=owner_h).status_code == 422

    # Two-way sending & retrieval work
    m1 = client.post("/buddy/chat", json={"recipient_id": BUDDY, "message_text": "Aaj 2 tasks complete kiye!"}, headers=owner_h)
    assert m1.status_code == 201 and m1.json()["sender_id"] == OWNER
    m2 = client.post("/buddy/chat", json={"recipient_id": OWNER, "message_text": "Shabash! Kal milte hain."}, headers=buddy_h)
    assert m2.status_code == 201 and m2.json()["sender_id"] == BUDDY

    owner_view = client.get(f"/buddy/chat/{BUDDY}", headers=owner_h)
    buddy_view = client.get(f"/buddy/chat/{OWNER}", headers=buddy_h)
    assert owner_view.status_code == 200 and len(owner_view.json()) == 2
    assert buddy_view.status_code == 200 and len(buddy_view.json()) == 2
    assert [m["message_text"] for m in owner_view.json()] == [
        "Aaj 2 tasks complete kiye!", "Shabash! Kal milte hain.",
    ]

    # Cross-user stranger denied on both read and write
    assert client.get(f"/buddy/chat/{OWNER}", headers=stranger_h).status_code == 403
    assert client.get(f"/buddy/chat/{BUDDY}", headers=stranger_h).status_code == 403
    assert client.post("/buddy/chat", json={"recipient_id": OWNER, "message_text": "Intrude"}, headers=stranger_h).status_code == 403

    # Revoking buddy immediately blocks both sending and reading for both sides
    assert client.post("/buddy/revoke", headers=owner_h).status_code == 200
    assert client.get(f"/buddy/chat/{OWNER}", headers=buddy_h).status_code == 403
    assert client.post("/buddy/chat", json={"recipient_id": OWNER, "message_text": "After revoke"}, headers=buddy_h).status_code == 403
    assert client.get(f"/buddy/chat/{BUDDY}", headers=owner_h).status_code == 403
    assert client.post("/buddy/chat", json={"recipient_id": BUDDY, "message_text": "After revoke"}, headers=owner_h).status_code == 403
    assert len(db["buddy_text_messages"]) == 2
