"""Day 4 deterministic analytics, procrastination patterns, and focus session tests."""
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.insights import compute_insights
from backend.main import app

USER_A = "6f1c2f1e-2d0a-4b5e-9d55-1b9a6e0c1a01"
USER_B = "9b2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e02"
GOAL_1 = "11111111-1111-4111-8111-111111111111"
GOAL_2 = "22222222-2222-4222-8222-222222222222"


# ---------------------------------------------------------------------------
# Pure deterministic insights tests
# ---------------------------------------------------------------------------

def test_insights_sparse_and_empty_data_reports_insufficient_data():
    today = datetime(2026, 12, 28, tzinfo=timezone.utc).date()
    empty = compute_insights([], [], [], [], today)
    assert empty["summary"]["completion_rate_pct"] is None
    assert empty["summary"]["streak_days"] == 0
    assert empty["patterns"]["sufficient_data"] is False
    assert empty["patterns"]["suggestions"] == []
    assert "insufficient data" in empty["patterns"]["message"].lower()

    # 4 due tasks over 2 days -> still below threshold (5 due / 3 days)
    tasks = [
        {"id": f"t{i}", "goal_id": GOAL_1, "title": f"Task {i}",
         "scheduled_date": (today - timedelta(days=i % 2)).isoformat(),
         "estimated_minutes": 30, "priority": "high", "status": "pending"}
        for i in range(4)
    ]
    sparse = compute_insights([{"id": GOAL_1, "title": "Goal A"}], tasks, [], [], today)
    assert sparse["patterns"]["sufficient_data"] is False
    assert sparse["patterns"]["due_tasks_count"] == 4
    assert sparse["patterns"]["distinct_due_days"] == 2
    assert sparse["patterns"]["suggestions"] == []


def test_insights_sufficient_data_exact_counts_denominators_and_streak():
    today = datetime(2026, 12, 28, tzinfo=timezone.utc).date()
    goals = [
        {"id": GOAL_1, "title": "DSA"},
        {"id": GOAL_2, "title": "English"},
    ]
    tasks = [
        # Completed today & yesterday -> 2-day streak
        {"id": "t1", "goal_id": GOAL_1, "title": "Arrays", "scheduled_date": today.isoformat(),
         "estimated_minutes": 30, "priority": "medium", "status": "completed"},
        {"id": "t2", "goal_id": GOAL_1, "title": "Trees", "scheduled_date": (today - timedelta(days=1)).isoformat(),
         "estimated_minutes": 45, "priority": "medium", "status": "completed"},
        # 3 overdue high-priority tasks across past days
        {"id": "t3", "goal_id": GOAL_1, "title": "Graphs", "scheduled_date": (today - timedelta(days=2)).isoformat(),
         "estimated_minutes": 30, "priority": "high", "status": "pending"},
        {"id": "t4", "goal_id": GOAL_2, "title": "Speaking", "scheduled_date": (today - timedelta(days=3)).isoformat(),
         "estimated_minutes": 20, "priority": "high", "status": "pending"},
        {"id": "t5", "goal_id": GOAL_2, "title": "Writing", "scheduled_date": (today - timedelta(days=3)).isoformat(),
         "estimated_minutes": 25, "priority": "low", "status": "pending"},
        # Future task -> scheduled, NOT due, NOT overdue
        {"id": "t6", "goal_id": GOAL_1, "title": "DP", "scheduled_date": (today + timedelta(days=2)).isoformat(),
         "estimated_minutes": 40, "priority": "high", "status": "pending"},
    ]
    check_ins = [
        {"id": "c1", "check_in_date": (today - timedelta(days=1)).isoformat(),
         "missed_task_ids": ["t3"], "reason": "Late office work"},
    ]
    result = compute_insights(goals, tasks, check_ins, [], today, days=7)
    s = result["summary"]
    assert s["total_scheduled"] == 6
    assert s["total_completed"] == 2
    assert s["completion_rate_pct"] == 33
    assert s["overdue_count"] == 3
    assert s["due_tasks_count"] == 5
    assert s["distinct_due_days"] == 4
    assert s["streak_days"] == 2
    assert s["completed_minutes"] == 75

    p = result["patterns"]
    assert p["sufficient_data"] is True
    assert p["message"] is None
    assert p["recurring_missed"] == [{"title": "Graphs", "count": 2}]
    assert p["reported_reasons"] == [{"reason": "Late office work", "count": 1}]
    assert len(p["suggestions"]) >= 1

    # Verify denominator on priority breakdown (future task t6 excluded from due)
    high = next(r for r in p["by_priority"] if r["priority"] == "high")
    assert high["overdue"] == 2 and high["due"] == 2 and high["overdue_rate_pct"] == 100


# ---------------------------------------------------------------------------
# API tests: /insights and /focus/* with in-memory Supabase stand-in
# ---------------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "public-fixture")
    monkeypatch.setenv("SARVAM_API_KEY", "")  # verify zero AI calls needed for Day 4!

    today = datetime.now(timezone.utc).date()
    db = {
        "profiles": [{"owner": USER_A, "name": "Asha", "language": "English", "timezone": "UTC",
                      "daily_minutes": 60, "rest_days": []}],
        "goals": [{"id": GOAL_1, "owner": USER_A, "title": "Python", "due_date": (today + timedelta(days=10)).isoformat(),
                   "start_date": (today - timedelta(days=5)).isoformat(), "daily_minutes": 60,
                   "priority": "high", "status": "active"}],
        "tasks": [{"id": "aaaa1111-1111-4111-8111-111111111111", "owner": USER_A, "goal_id": GOAL_1,
                   "title": "Loops", "scheduled_date": today.isoformat(), "estimated_minutes": 25,
                   "priority": "high", "status": "pending"}],
        "check_ins": [],
        "schedule_history": [],
        "focus_sessions": [],
    }

    def match(row, params):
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
        if path.startswith("/rest/v1/"):
            table = path.rsplit("/", 1)[-1]
            rows = db.get(table, [])
            params = dict(request.url.params)
            if request.method == "GET":
                return httpx.Response(200, json=[r for r in rows if match(r, params)])
            if request.method == "POST":
                payload = json.loads(request.content)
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
        client.headers["Authorization"] = "Bearer user-a"
        yield client, db
        client.portal.call(upstream_client.aclose)


def test_day4_routes_require_auth(env):
    client, _ = env
    h = {"Authorization": ""}
    assert client.get("/insights", headers=h).status_code == 401
    assert client.get("/focus/sessions", headers=h).status_code == 401
    assert client.get("/focus/active", headers=h).status_code == 401
    assert client.post("/focus/sessions", json={}, headers=h).status_code == 401


def test_insights_endpoint_works_without_sarvam_key(env):
    client, _ = env
    res = client.get("/insights?days=7")
    assert res.status_code == 200
    body = res.json()
    assert body["summary"]["total_scheduled"] == 1
    assert body["patterns"]["sufficient_data"] is False


def test_focus_lifecycle_pause_resume_idempotent_end_and_cross_user(env):
    client, db = env
    task_id = db["tasks"][0]["id"]

    # Start session linked to task
    s1 = client.post("/focus/sessions", json={"task_id": task_id, "mode": "focus", "duration_minutes": 25})
    assert s1.status_code == 201
    sid = s1.json()["id"]
    assert s1.json()["status"] == "running"

    # Cannot start a second active session
    dup = client.post("/focus/sessions", json={"mode": "break", "duration_minutes": 5})
    assert dup.status_code == 409

    # Cross-user cannot pause/resume/end User A's session
    assert client.post(f"/focus/sessions/{sid}/pause", headers={"Authorization": "Bearer user-b"}).status_code == 404
    assert client.post(f"/focus/sessions/{sid}/end", headers={"Authorization": "Bearer user-b"}).status_code == 404

    # Simulate 120s of running time, then pause -> elapsed saved, paused_at set
    row = db["focus_sessions"][0]
    row["last_resumed_at"] = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
    paused = client.post(f"/focus/sessions/{sid}/pause")
    assert paused.status_code == 200 and paused.json()["status"] == "paused"
    elapsed_at_pause = paused.json()["elapsed_active_seconds"]
    assert 119 <= elapsed_at_pause <= 125

    # Active restore on refresh excludes paused time
    active = client.get("/focus/active").json()
    assert active["id"] == sid and active["computed_elapsed_seconds"] == elapsed_at_pause

    # Resume -> running again
    resumed = client.post(f"/focus/sessions/{sid}/resume")
    assert resumed.status_code == 200 and resumed.json()["status"] == "running"

    # End -> idempotent on repeat call, does NOT mark task complete
    end1 = client.post(f"/focus/sessions/{sid}/end")
    assert end1.status_code == 200 and end1.json()["already_ended"] is False
    assert db["tasks"][0]["status"] == "pending"  # never auto-completes task!

    end2 = client.post(f"/focus/sessions/{sid}/end")
    assert end2.status_code == 200 and end2.json()["already_ended"] is True
    assert client.get("/focus/active").json() is None
