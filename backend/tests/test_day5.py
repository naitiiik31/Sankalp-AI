"""Day 5 v0.5 tests: idempotent task completion milestones + energy-aware smart planner."""
from datetime import date, datetime, timedelta, timezone
import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.celebrations import compute_milestones
from backend.main import app
from backend.scheduler import propose_energy_plan

USER_A = "6f1c2f1e-2d0a-4b5e-9d55-1b9a6e0c1a01"
USER_B = "9b2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e02"
GOAL_1 = "11111111-1111-4111-8111-111111111111"


# ---------------------------------------------------------------------------
# Pure milestone calculation tests
# ---------------------------------------------------------------------------

def test_milestones_first_daily_full_day_streaks_and_goal_completion():
    today = date(2026, 12, 29)
    goals = [{"id": GOAL_1, "title": "Python Mastery", "status": "active"}]

    # 30 consecutive days completed -> earns streak_3, streak_7, streak_14, streak_30,
    # first_task, first_full_day, and goal_completed. Plus 5 completed today -> daily_3 & daily_5.
    tasks = [
        {"id": f"d-{i}", "goal_id": GOAL_1, "title": f"Day {i}",
         "scheduled_date": (today - timedelta(days=i)).isoformat(),
         "estimated_minutes": 20, "priority": "medium", "status": "completed"}
        for i in range(30)
    ]
    for extra in range(4):
        tasks.append({
            "id": f"today-extra-{extra}", "goal_id": GOAL_1, "title": f"Extra {extra}",
            "scheduled_date": today.isoformat(), "estimated_minutes": 15,
            "priority": "high", "status": "completed",
        })

    earned, summary = compute_milestones(goals, tasks, today)
    keys = {m["milestone_key"] for m in earned}
    assert {
        "first_task", "daily_3", "daily_5", "first_full_day",
        "streak_3", "streak_7", "streak_14", "streak_30",
        f"goal_completed:{GOAL_1}",
    } <= keys
    assert summary["today_summary"]["completed"] == 5
    assert summary["today_summary"]["remaining"] == 0
    assert summary["today_summary"]["completion_pct"] == 100
    assert summary["today_summary"]["streak_days"] == 30
    assert summary["weekly_summary"]["best_streak"] == 30


# ---------------------------------------------------------------------------
# Pure energy-aware scheduler tests
# ---------------------------------------------------------------------------

def test_energy_prioritization_low_medium_high_and_dependencies():
    today = date(2026, 12, 29)  # Tuesday
    profile = {"daily_minutes": 60, "rest_days": []}
    goals = [{"id": GOAL_1, "due_date": (today + timedelta(days=10)).isoformat(), "status": "active"}]
    tasks = [
        {"id": "big-high", "goal_id": GOAL_1, "title": "Deep DSA", "scheduled_date": today.isoformat(),
         "estimated_minutes": 45, "priority": "high", "status": "pending"},
        {"id": "small-low", "goal_id": GOAL_1, "title": "Quick notes", "scheduled_date": today.isoformat(),
         "estimated_minutes": 15, "priority": "low", "status": "pending"},
        {"id": "med-med", "goal_id": GOAL_1, "title": "Read chapter", "scheduled_date": today.isoformat(),
         "estimated_minutes": 30, "priority": "medium", "status": "pending"},
    ]

    # Low energy, 30 min -> picks smaller task (15m) first, defers big-high & med-med
    low = propose_energy_plan(profile, goals, tasks, today, energy_level="low", available_minutes=30)
    assert low["selected_today"][0]["task_id"] == "small-low"
    assert sum(t["estimated_minutes"] for t in low["selected_today"]) <= 30
    assert {c["task_id"] for c in low["changes"]} == {"big-high", "med-med"}

    # High energy, 45 min -> picks demanding high-impact task (45m) first
    high = propose_energy_plan(profile, goals, tasks, today, energy_level="high", available_minutes=45)
    assert [t["task_id"] for t in high["selected_today"]] == ["big-high"]

    # Medium energy, 45 min -> balances priority & duration (high fits!)
    med = propose_energy_plan(profile, goals, tasks, today, energy_level="medium", available_minutes=45)
    assert [t["task_id"] for t in med["selected_today"]] == ["big-high"]


def test_energy_plan_respects_dependencies_and_deadlines():
    today = date(2026, 12, 29)
    profile = {"daily_minutes": 60, "rest_days": []}
    goals = [{"id": GOAL_1, "due_date": today.isoformat(), "status": "active"}]
    tasks = [
        {"id": "pre", "goal_id": GOAL_1, "title": "Prereq", "scheduled_date": today.isoformat(),
         "estimated_minutes": 45, "priority": "low", "status": "pending"},
        {"id": "dep", "goal_id": GOAL_1, "title": "Dependent", "scheduled_date": today.isoformat(),
         "estimated_minutes": 15, "priority": "high", "status": "pending", "depends_on_task_id": "pre"},
    ]
    # Only 20 min today -> prereq cannot fit AND due today -> both unscheduled (never dropped or extended!)
    res = propose_energy_plan(profile, goals, tasks, today, energy_level="low", available_minutes=20)
    assert res["selected_today"] == []
    assert res["changes"] == []
    assert {u["task_id"] for u in res["unscheduled"]} == {"pre", "dep"}


# ---------------------------------------------------------------------------
# API tests: /achievements, /energy/*, /schedule/energy-propose
# ---------------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "public-fixture")
    monkeypatch.setenv("SARVAM_API_KEY", "")  # zero LLM calls required!

    today = datetime.now(timezone.utc).date()
    db = {
        "profiles": [{"owner": USER_A, "name": "Asha", "language": "English", "timezone": "UTC",
                      "daily_minutes": 60, "rest_days": []}],
        "goals": [{"id": GOAL_1, "owner": USER_A, "title": "Build App",
                   "start_date": (today - timedelta(days=2)).isoformat(),
                   "due_date": (today + timedelta(days=10)).isoformat(),
                   "daily_minutes": 60, "priority": "high", "status": "active"}],
        "tasks": [
            {"id": "aaaa1111-1111-4111-8111-111111111111", "owner": USER_A, "goal_id": GOAL_1,
             "title": "Completed intro", "scheduled_date": today.isoformat(),
             "estimated_minutes": 15, "priority": "low", "status": "completed", "depends_on_task_id": None},
            {"id": "bbbb2222-2222-4222-8222-222222222222", "owner": USER_A, "goal_id": GOAL_1,
             "title": "Heavy API work", "scheduled_date": today.isoformat(),
             "estimated_minutes": 45, "priority": "high", "status": "pending", "depends_on_task_id": None},
        ],
        "user_achievements": [],
        "energy_check_ins": [],
        "schedule_proposals": [],
        "schedule_history": [],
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
        caller = USER_B if request.headers.get("Authorization") == "Bearer user-b" else USER_A
        if path == "/auth/v1/user":
            return httpx.Response(200, json={"id": caller})
        if path == "/rest/v1/rpc/apply_schedule_proposal":
            body = json.loads(request.content)
            pid = body["target_proposal_id"]
            prop = next((p for p in db["schedule_proposals"] if p["id"] == pid and p["owner"] == caller), None)
            if not prop:
                return httpx.Response(404, json={"code": "PT404"})
            for c in prop["changes"]:
                t = next(t for t in db["tasks"] if t["id"] == c["task_id"] and t["owner"] == caller)
                t["scheduled_date"] = c["to_date"]
            prop["status"] = "approved"
            return httpx.Response(200, json={"id": pid, "status": "approved", "already_applied": False, "applied_count": len(prop["changes"])})
        if path.startswith("/rest/v1/"):
            table = path.rsplit("/", 1)[-1]
            rows = db.get(table, [])
            params = dict(request.url.params)
            if request.method == "GET":
                return httpx.Response(200, json=[r for r in rows if match(r, params)])
            if request.method == "POST":
                payload = json.loads(request.content)
                prefer = request.headers.get("Prefer", "")
                on_conflict = request.url.params.get("on_conflict", "")
                if "merge-duplicates" in prefer and table == "energy_check_ins":
                    assert on_conflict == "owner,check_in_date"
                    existing = next((r for r in rows if r["owner"] == payload["owner"] and r["check_in_date"] == payload["check_in_date"]), None)
                    if existing:
                        existing.update(payload)
                        return httpx.Response(200, json=[existing])
                if "ignore-duplicates" in prefer and table == "user_achievements":
                    assert on_conflict == "owner,milestone_key"
                    existing = next((r for r in rows if r["owner"] == payload["owner"] and r["milestone_key"] == payload["milestone_key"]), None)
                    if existing:
                        return httpx.Response(200, json=[])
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


def test_day5_routes_require_auth(env):
    client, _ = env
    h = {"Authorization": ""}
    assert client.get("/achievements", headers=h).status_code == 401
    assert client.post("/achievements/evaluate", headers=h).status_code == 401
    assert client.get("/energy/today", headers=h).status_code == 401
    assert client.put("/energy/today", json={"energy_level": "low", "available_minutes": 30}, headers=h).status_code == 401
    assert client.post("/schedule/energy-propose", json={"energy_level": "low", "available_minutes": 30}, headers=h).status_code == 401


def test_achievements_dedup_on_repeat_and_cross_user_isolation(env):
    client, db = env
    # First evaluation awards first_task
    r1 = client.post("/achievements/evaluate").json()
    assert len(r1["newly_earned"]) == 1
    assert r1["newly_earned"][0]["milestone_key"] == "first_task"

    # Refresh / repeat call does NOT duplicate celebrations
    r2 = client.get("/achievements").json()
    assert r2["newly_earned"] == []
    assert len(db["user_achievements"]) == 1

    # User B does not see User A's achievements
    rb = client.get("/achievements", headers={"Authorization": "Bearer user-b"}).json()
    assert rb["all_achievements"] == []


def test_energy_checkin_upsert_and_human_approved_proposal(env):
    client, db = env
    today = datetime.now(timezone.utc).date().isoformat()

    # Save & update today's energy check-in (one row per user per day)
    c1 = client.put("/energy/today", json={"energy_level": "high", "available_minutes": 120})
    assert c1.status_code == 200
    c2 = client.put("/energy/today", json={"energy_level": "low", "available_minutes": 30})
    assert c2.status_code == 200 and c2.json()["energy_level"] == "low"
    assert len(db["energy_check_ins"]) == 1

    # Generate adaptive proposal -> existing task NOT modified before approval!
    prop_res = client.post("/schedule/energy-propose", json={"energy_level": "low", "available_minutes": 30})
    assert prop_res.status_code == 201
    proposal = prop_res.json()["proposal"]
    assert proposal["status"] == "pending" and len(proposal["changes"]) == 1
    assert db["tasks"][1]["scheduled_date"] == today  # unchanged!

    # Reject preserves state
    assert client.post(f"/schedule/{proposal['id']}/reject").status_code == 200
    assert db["tasks"][1]["scheduled_date"] == today

    # Regenerate & approve -> deferred task moves off today
    prop2 = client.post("/schedule/energy-propose", json={"energy_level": "low", "available_minutes": 30}).json()["proposal"]
    assert client.post(f"/schedule/{prop2['id']}/approve").status_code == 200
    assert db["tasks"][1]["scheduled_date"] > today


def test_energy_checkin_same_day_update_and_cross_user_isolation(env):
    client, db = env
    today = datetime.now(timezone.utc).date().isoformat()
    user_a_h = {"Authorization": "Bearer user-a"}
    user_b_h = {"Authorization": "Bearer user-b"}

    first = client.put("/energy/today", json={"energy_level": "high", "available_minutes": 90}, headers=user_a_h)
    assert first.status_code == 200
    row_id = first.json()["id"]

    # Same user, same day updates the existing row in place (same id, no duplicate)
    updated = client.put("/energy/today", json={"energy_level": "low", "available_minutes": 20}, headers=user_a_h)
    assert updated.status_code == 200
    assert updated.json()["id"] == row_id
    assert updated.json()["energy_level"] == "low"
    assert updated.json()["available_minutes"] == 20
    assert len([r for r in db["energy_check_ins"] if r["owner"] == USER_A]) == 1

    # Another user saving on the same day creates their own row and cannot modify User A's row
    b_res = client.put("/energy/today", json={"energy_level": "medium", "available_minutes": 45}, headers=user_b_h)
    assert b_res.status_code == 200
    a_row = next(r for r in db["energy_check_ins"] if r["owner"] == USER_A)
    assert a_row["energy_level"] == "low" and a_row["available_minutes"] == 20
    assert a_row["check_in_date"] == today


def test_achievement_concurrent_duplicate_conflict_ignored_gracefully(monkeypatch):
    """Simulate a race where another request inserts the milestone between SELECT and INSERT."""
    monkeypatch.setenv("SUPABASE_URL", "https://supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "public-fixture")
    today = datetime.now(timezone.utc).date()
    achievements_table: list[dict] = []
    seen_select = {"count": 0}

    def upstream(request: httpx.Request):
        path = request.url.path
        if path == "/auth/v1/user":
            return httpx.Response(200, json={"id": USER_A})
        if path.endswith("/profiles"):
            return httpx.Response(200, json=[{"owner": USER_A, "name": "Asha", "timezone": "UTC", "daily_minutes": 60, "rest_days": []}])
        if path.endswith("/goals"):
            return httpx.Response(200, json=[{"id": GOAL_1, "owner": USER_A, "title": "G", "status": "active"}])
        if path.endswith("/tasks"):
            return httpx.Response(200, json=[{
                "id": "t1", "owner": USER_A, "goal_id": GOAL_1, "title": "T",
                "scheduled_date": today.isoformat(), "estimated_minutes": 15, "priority": "low", "status": "completed",
            }])
        if path.endswith("/user_achievements") and request.method == "GET":
            seen_select["count"] += 1
            # First SELECT returns empty (simulating pre-race snapshot)
            return httpx.Response(200, json=[])
        if path.endswith("/user_achievements") and request.method == "POST":
            assert request.url.params.get("on_conflict") == "owner,milestone_key"
            assert "ignore-duplicates" in request.headers.get("Prefer", "")
            # Simulate concurrent writer already inserted the row -> PostgREST returns []
            if achievements_table:
                return httpx.Response(200, json=[])
            payload = json.loads(request.content)
            row = {"id": str(uuid4()), **payload}
            achievements_table.append(row)
            return httpx.Response(201, json=[row])
        return httpx.Response(404)

    with TestClient(app) as client:
        upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        app.state.http = upstream_client
        headers = {"Authorization": "Bearer user-a"}
        r1 = client.post("/achievements/evaluate", headers=headers)
        r2 = client.post("/achievements/evaluate", headers=headers)
        client.portal.call(upstream_client.aclose)

    assert r1.status_code == 200 and len(r1.json()["newly_earned"]) == 1
    assert r2.status_code == 200 and r2.json()["newly_earned"] == []
    assert len(achievements_table) == 1
