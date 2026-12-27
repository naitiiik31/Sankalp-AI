"""Day 3 agentic action & deterministic scheduler tests (mocked providers & in-memory DB)."""
from datetime import date, datetime, timedelta, timezone
import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import voice
from backend.main import app
from backend.scheduler import compute_snapshot_hash, propose_recovery

TODAY = date(2026, 12, 27)  # Sunday (weekday == 6)
MONDAY = date(2026, 12, 28)
TUESDAY = date(2026, 12, 29)
USER_A = "6f1c2f1e-2d0a-4b5e-9d55-1b9a6e0c1a01"
USER_B = "9b2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e02"
GOAL_1 = "11111111-1111-4111-8111-111111111111"
GOAL_2 = "22222222-2222-4222-8222-222222222222"


# ---------------------------------------------------------------------------
# Pure deterministic scheduler acceptance tests
# ---------------------------------------------------------------------------

def test_scheduler_no_overload_90_of_120_with_45_missed():
    """Fixture: 90/120 booked today and 45-min missed task must NOT overload today."""
    profile = {"daily_minutes": 120, "rest_days": []}
    goals = [{"id": GOAL_1, "due_date": "2027-01-10", "status": "active"}]
    tasks = [
        {"id": "t-booked", "goal_id": GOAL_1, "title": "Booked", "scheduled_date": TODAY.isoformat(),
         "estimated_minutes": 90, "priority": "medium", "status": "pending"},
        {"id": "t-missed", "goal_id": GOAL_1, "title": "Missed 45m", "scheduled_date": (TODAY - timedelta(days=1)).isoformat(),
         "estimated_minutes": 45, "priority": "high", "status": "pending"},
    ]
    result = propose_recovery(profile, goals, tasks, TODAY)
    assert len(result["changes"]) == 1
    assert result["changes"][0]["to_date"] == MONDAY.isoformat()
    assert not result["unscheduled"]
    cap_today = next((d for d in result["day_capacity"] if d["date"] == TODAY.isoformat()), None)
    assert cap_today is None  # nothing added to today
    cap_mon = next(d for d in result["day_capacity"] if d["date"] == MONDAY.isoformat())
    assert cap_mon["booked_after"] == 45 and cap_mon["limit"] == 120


def test_scheduler_respects_zero_availability_tomorrow():
    profile = {"daily_minutes": 60, "rest_days": []}
    goals = [{"id": GOAL_1, "due_date": "2027-01-10", "status": "active"}]
    tasks = [
        {"id": "t-today-full", "goal_id": GOAL_1, "title": "Full today", "scheduled_date": TODAY.isoformat(),
         "estimated_minutes": 60, "priority": "medium", "status": "pending"},
        {"id": "t-missed", "goal_id": GOAL_1, "title": "Missed", "scheduled_date": (TODAY - timedelta(days=1)).isoformat(),
         "estimated_minutes": 30, "priority": "high", "status": "pending"},
    ]
    result = propose_recovery(profile, goals, tasks, TODAY, tomorrow_minutes=0)
    assert result["changes"][0]["to_date"] == TUESDAY.isoformat()
    mon_cap = next(d for d in result["day_capacity"] if d["date"] == MONDAY.isoformat())
    assert mon_cap["limit"] == 0 and mon_cap["booked_after"] == 0


def test_scheduler_respects_rest_days():
    # Today is Sunday (6) which is a rest day.
    profile = {"daily_minutes": 60, "rest_days": [6]}
    goals = [{"id": GOAL_1, "due_date": "2027-01-10", "status": "active"}]
    tasks = [
        {"id": "t-missed", "goal_id": GOAL_1, "title": "Missed", "scheduled_date": (TODAY - timedelta(days=2)).isoformat(),
         "estimated_minutes": 30, "priority": "medium", "status": "pending"},
    ]
    result = propose_recovery(profile, goals, tasks, TODAY)
    assert result["changes"][0]["to_date"] == MONDAY.isoformat()


def test_scheduler_impossible_deadline_reports_unscheduled():
    profile = {"daily_minutes": 60, "rest_days": []}
    goals = [{"id": GOAL_1, "due_date": (TODAY - timedelta(days=1)).isoformat(), "status": "active"}]
    tasks = [
        {"id": "t-missed", "goal_id": GOAL_1, "title": "Late task", "scheduled_date": (TODAY - timedelta(days=2)).isoformat(),
         "estimated_minutes": 30, "priority": "high", "status": "pending"},
    ]
    result = propose_recovery(profile, goals, tasks, TODAY)
    assert result["changes"] == []
    assert len(result["unscheduled"]) == 1
    assert "deadline" in result["unscheduled"][0]["reason"].lower()


def test_scheduler_preserves_completed_tasks_and_dependencies():
    profile = {"daily_minutes": 60, "rest_days": []}
    goals = [{"id": GOAL_1, "due_date": "2027-01-10", "status": "active"}]
    tasks = [
        {"id": "t-done", "goal_id": GOAL_1, "title": "Done", "scheduled_date": (TODAY - timedelta(days=3)).isoformat(),
         "estimated_minutes": 30, "priority": "high", "status": "completed"},
        {"id": "t-prereq", "goal_id": GOAL_1, "title": "Prereq", "scheduled_date": (TODAY - timedelta(days=2)).isoformat(),
         "estimated_minutes": 40, "priority": "low", "status": "pending"},
        {"id": "t-dep", "goal_id": GOAL_1, "title": "Dependent", "scheduled_date": (TODAY - timedelta(days=1)).isoformat(),
         "estimated_minutes": 40, "priority": "high", "status": "pending", "depends_on_task_id": "t-prereq"},
    ]
    result = propose_recovery(profile, goals, tasks, TODAY)
    by_id = {c["task_id"]: c for c in result["changes"]}
    assert "t-done" not in by_id  # completed preserved
    assert by_id["t-prereq"]["to_date"] <= by_id["t-dep"]["to_date"]
    assert by_id["t-prereq"]["to_date"] == TODAY.isoformat()
    assert by_id["t-dep"]["to_date"] == MONDAY.isoformat()


def test_scheduler_detects_dependency_cycle():
    profile = {"daily_minutes": 60, "rest_days": []}
    goals = [{"id": GOAL_1, "due_date": "2027-01-10", "status": "active"}]
    tasks = [
        {"id": "a", "goal_id": GOAL_1, "title": "A", "scheduled_date": (TODAY - timedelta(days=1)).isoformat(),
         "estimated_minutes": 20, "priority": "medium", "status": "pending", "depends_on_task_id": "b"},
        {"id": "b", "goal_id": GOAL_1, "title": "B", "scheduled_date": (TODAY - timedelta(days=1)).isoformat(),
         "estimated_minutes": 20, "priority": "medium", "status": "pending", "depends_on_task_id": "a"},
    ]
    result = propose_recovery(profile, goals, tasks, TODAY)
    assert result["changes"] == []
    assert len(result["unscheduled"]) == 2
    assert "cycle" in result["unscheduled"][0]["reason"].lower()


def test_scheduler_three_missed_days_ranked_by_priority_and_deadline():
    profile = {"daily_minutes": 60, "rest_days": [6]}  # Sun off
    goals = [
        {"id": GOAL_1, "due_date": "2027-01-05", "status": "active"},
        {"id": GOAL_2, "due_date": "2026-12-30", "status": "active"},
    ]
    tasks = [
        {"id": "low", "goal_id": GOAL_1, "title": "Low", "scheduled_date": (TODAY - timedelta(days=3)).isoformat(),
         "estimated_minutes": 30, "priority": "low", "status": "pending"},
        {"id": "high", "goal_id": GOAL_2, "title": "High", "scheduled_date": (TODAY - timedelta(days=2)).isoformat(),
         "estimated_minutes": 30, "priority": "high", "status": "pending"},
        {"id": "med", "goal_id": GOAL_1, "title": "Med", "scheduled_date": (TODAY - timedelta(days=1)).isoformat(),
         "estimated_minutes": 30, "priority": "medium", "status": "pending"},
    ]
    result = propose_recovery(profile, goals, tasks, TODAY, tomorrow_minutes=60)
    assert [c["task_id"] for c in result["changes"]] == ["high", "med", "low"]
    # High + Med fit on Monday (60 min); Low rolls to Tuesday
    assert result["changes"][0]["to_date"] == MONDAY.isoformat()
    assert result["changes"][1]["to_date"] == MONDAY.isoformat()
    assert result["changes"][2]["to_date"] == TUESDAY.isoformat()


# ---------------------------------------------------------------------------
# API / Agent integration tests with in-memory Supabase stand-in
# ---------------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "public-fixture")
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-fixture")
    voice.usage.clear()
    voice.audio_cache.clear()

    today_real = datetime.now(timezone.utc).date()
    db = {
        "profiles": [{"owner": USER_A, "name": "Asha", "language": "Hindi", "timezone": "UTC",
                      "daily_minutes": 60, "rest_days": []}],
        "goals": [
            {"id": GOAL_1, "owner": USER_A, "title": "Learn Python", "description": "",
             "start_date": (today_real - timedelta(days=5)).isoformat(),
             "due_date": (today_real + timedelta(days=14)).isoformat(),
             "daily_minutes": 60, "priority": "high", "status": "active"},
        ],
        "tasks": [
            {"id": "aaaa1111-1111-4111-8111-111111111111", "owner": USER_A, "goal_id": GOAL_1,
             "title": "Python loops practice", "scheduled_date": (today_real - timedelta(days=3)).isoformat(),
             "estimated_minutes": 30, "priority": "high", "status": "pending", "depends_on_task_id": None},
            {"id": "bbbb2222-2222-4222-8222-222222222222", "owner": USER_A, "goal_id": GOAL_1,
             "title": "Python functions practice", "scheduled_date": (today_real - timedelta(days=1)).isoformat(),
             "estimated_minutes": 30, "priority": "medium", "status": "pending", "depends_on_task_id": None},
        ],
        "check_ins": [],
        "schedule_proposals": [],
        "schedule_history": [],
    }
    state = {"agent_reply": {"action": "chat", "reply": "Namaste!", "args": {}}, "today": today_real}

    def match_params(row, params):
        for k, v in params.items():
            if k in ("order", "limit", "offset", "select"):
                continue
            if v.startswith("eq.") and str(row.get(k)) != v[3:]:
                return False
        return True

    def upstream(request: httpx.Request):
        path = request.url.path
        auth_hdr = request.headers.get("Authorization", "")
        caller = USER_B if auth_hdr == "Bearer user-b" else USER_A

        if path == "/auth/v1/user":
            return httpx.Response(200, json={"id": caller})

        if path.startswith("/rest/v1/rpc/apply_schedule_proposal"):
            body = json.loads(request.content)
            pid = body["target_proposal_id"]
            prop = next((p for p in db["schedule_proposals"] if p["id"] == pid and p["owner"] == caller), None)
            if not prop:
                return httpx.Response(404, json={"code": "PT404"})
            if prop["status"] == "approved":
                return httpx.Response(200, json={"id": pid, "status": "approved", "already_applied": True, "applied_count": len(prop["changes"])})
            if prop["status"] != "pending":
                return httpx.Response(409, json={"code": "PT409"})
            for c in prop["changes"]:
                t = next(t for t in db["tasks"] if t["id"] == c["task_id"] and t["owner"] == caller)
                t["scheduled_date"] = c["to_date"]
                db["schedule_history"].append({
                    "id": str(uuid4()), "owner": caller, "proposal_id": pid,
                    "task_id": t["id"], "task_title": t["title"],
                    "from_date": c["from_date"], "to_date": c["to_date"], "reason": c["reason"],
                    "applied_at": datetime.now(timezone.utc).isoformat(),
                })
            prop["status"] = "approved"
            prop["decided_at"] = datetime.now(timezone.utc).isoformat()
            return httpx.Response(200, json={"id": pid, "status": "approved", "already_applied": False, "applied_count": len(prop["changes"])})

        if path.startswith("/rest/v1/"):
            table = path.rsplit("/", 1)[-1]
            rows = db.get(table, [])
            params = dict(request.url.params)
            if request.method == "GET":
                return httpx.Response(200, json=[r for r in rows if match_params(r, params)])
            if request.method == "POST":
                payload = json.loads(request.content)
                row = {"id": payload.get("id") or str(uuid4()), **payload, "created_at": datetime.now(timezone.utc).isoformat()}
                rows.append(row)
                return httpx.Response(201, json=[row])
            if request.method == "PATCH":
                payload = json.loads(request.content)
                updated = []
                for r in rows:
                    if match_params(r, params):
                        r.update(payload)
                        updated.append(r)
                return httpx.Response(200, json=updated)

        if path == "/v2/chat/completions":
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(state["agent_reply"])}}]})
        return httpx.Response(404)

    with TestClient(app) as client:
        upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        app.state.http = upstream_client
        client.headers["Authorization"] = "Bearer user-a"
        yield client, db, state
        client.portal.call(upstream_client.aclose)


def test_day3_routes_require_auth(env):
    client, _, _ = env
    h = {"Authorization": ""}
    assert client.post("/schedule/propose", json={}, headers=h).status_code == 401
    assert client.post("/check-ins", json={}, headers=h).status_code == 401
    assert client.post("/coach/action", json={"messages": [{"role": "user", "content": "hi"}]}, headers=h).status_code == 401


def test_propose_reject_approve_idempotent_and_cross_user(env):
    client, db, _ = env
    original_dates = {t["id"]: t["scheduled_date"] for t in db["tasks"]}

    # Propose & Reject preserves state
    p1 = client.post("/schedule/propose", json={"reason": "Missed 3 days", "tomorrow_minutes": 60})
    assert p1.status_code == 201
    prop1 = p1.json()
    assert prop1["status"] == "pending" and len(prop1["changes"]) == 2
    rej = client.post(f"/schedule/{prop1['id']}/reject")
    assert rej.status_code == 200 and rej.json()["status"] == "rejected"
    assert {t["id"]: t["scheduled_date"] for t in db["tasks"]} == original_dates

    # Cross-user cannot approve/reject User A's proposal
    p2 = client.post("/schedule/propose", json={"reason": "Retry", "tomorrow_minutes": 60}).json()
    assert client.post(f"/schedule/{p2['id']}/approve", headers={"Authorization": "Bearer user-b"}).status_code == 404
    assert client.post(f"/schedule/{p2['id']}/reject", headers={"Authorization": "Bearer user-b"}).status_code == 404

    # Approve applies atomically & logs history
    app1 = client.post(f"/schedule/{p2['id']}/approve")
    assert app1.status_code == 200 and app1.json()["already_applied"] is False
    assert all(t["scheduled_date"] >= datetime.now(timezone.utc).date().isoformat() for t in db["tasks"])
    hist = client.get("/schedule/history").json()
    assert len(hist) == 2

    # Duplicate approval is idempotent
    app2 = client.post(f"/schedule/{p2['id']}/approve")
    assert app2.status_code == 200 and app2.json()["already_applied"] is True
    assert len(client.get("/schedule/history").json()) == 2


def test_stale_and_expired_proposals_rejected(env):
    client, db, _ = env
    prop = client.post("/schedule/propose", json={"reason": "test"}).json()
    # Mutate task behind the proposal -> stale
    db["tasks"][0]["estimated_minutes"] = 45
    assert client.post(f"/schedule/{prop['id']}/approve").status_code == 409

    # Expired proposal -> 409 and marked expired
    prop2 = client.post("/schedule/propose", json={"reason": "test2"}).json()
    row = next(p for p in db["schedule_proposals"] if p["id"] == prop2["id"])
    row["expires_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    assert client.post(f"/schedule/{prop2['id']}/approve").status_code == 409
    assert row["status"] == "expired"


def test_checkin_creation_and_ownership(env):
    client, db, _ = env
    res = client.post("/check-ins", json={
        "missed_task_ids": [db["tasks"][0]["id"]],
        "reason": "Travel",
        "tomorrow_minutes": 45,
    })
    assert res.status_code == 201
    assert len(client.get("/check-ins").json()) == 1
    bad = client.post("/check-ins", json={"missed_task_ids": [str(uuid4())]})
    assert bad.status_code == 404


def test_coach_action_create_complete_ambiguous_progress_and_reschedule(env):
    client, db, state = env

    # 1. create_task returns preview without mutating DB
    state["agent_reply"] = {
        "action": "create_task",
        "reply": "Maine preview bana diya hai, confirm karein.",
        "args": {"title": "Revise lists", "estimated_minutes": 25, "priority": "high"},
    }
    r = client.post("/coach/action", json={"language": "Hinglish", "messages": [{"role": "user", "content": "Add task Revise lists"}]})
    assert r.status_code == 200
    body = r.json()
    assert body["requires_confirmation"] is True and body["status"] == "preview"
    assert len(db["tasks"]) == 2  # NOT mutated

    # 2. Ambiguous complete_task asks for clarification
    state["agent_reply"] = {
        "action": "complete_task",
        "reply": "Kaunsa task?",
        "args": {"task_title": "Python practice"},
    }
    r = client.post("/coach/action", json={"language": "Hindi", "messages": [{"role": "user", "content": "Python practice ho gaya"}]})
    assert r.status_code == 200 and r.json()["status"] == "clarify"
    assert len(r.json()["candidates"]) == 2

    # 3. Exact complete_task returns preview without mutating DB
    state["agent_reply"] = {
        "action": "complete_task",
        "reply": "Confirm karein.",
        "args": {"task_title": "Python loops practice"},
    }
    r = client.post("/coach/action", json={"language": "Hindi", "messages": [{"role": "user", "content": "Python loops complete"}]})
    assert r.status_code == 200 and r.json()["status"] == "preview"
    assert db["tasks"][0]["status"] == "pending"  # NOT mutated

    # 4. view_progress returns deterministic DB stats
    state["agent_reply"] = {"action": "view_progress", "reply": "Aapka progress:", "args": {}}
    r = client.post("/coach/action", json={"language": "Hinglish", "messages": [{"role": "user", "content": "How am I doing?"}]})
    assert r.status_code == 200 and r.json()["progress"]["overdue_tasks"] == 2

    # 5. propose_reschedule creates check-in + pending proposal without mutating tasks
    state["agent_reply"] = {
        "action": "propose_reschedule",
        "reply": "Maine recovery plan banaya hai.",
        "args": {"tomorrow_minutes": 60, "reason": "Missed three days"},
    }
    r = client.post("/coach/action", json={"language": "English", "messages": [{"role": "user", "content": "I missed three days; I have one hour tomorrow."}]})
    assert r.status_code == 200
    body = r.json()
    assert body["proposal"]["status"] == "pending" and len(body["proposal"]["changes"]) == 2
    assert len(db["check_ins"]) >= 1
    assert all(t["scheduled_date"] < state["today"].isoformat() for t in db["tasks"])  # NOT mutated yet
