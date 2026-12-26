import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import app


GOAL = {
    "title": "Prepare for an exam", "start_date": "2026-12-21", "due_date": "2026-12-27",
    "daily_minutes": 60,
}
PROFILE = {
    "name": "Asha", "language": "English", "timezone": "Asia/Kolkata",
    "daily_minutes": 60, "rest_days": [6],
}
PLAN = {
    "milestones": [{"title": "Finish revision", "due_date": "2026-12-26", "estimated_minutes": 180}],
    "tasks": [
        {"title": "Review one topic", "scheduled_date": f"2026-12-{day}", "estimated_minutes": 30, "priority": "medium"}
        for day in range(21, 27)
    ],
}


def provider_json(tasks=PLAN["tasks"], milestones=PLAN["milestones"]):
    return json.dumps({
        "milestones": milestones,
        "tasks": {
            task["scheduled_date"]: {key: value for key, value in task.items() if key != "scheduled_date"}
            for task in tasks
        },
    })


@pytest.fixture
def application(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "public-fixture")
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-fixture")
    owners = {"user-a": str(uuid4()), "user-b": str(uuid4())}
    calls = []
    records = {"goals": {}, "tasks": {}}
    mock = {"sarvam_status": 200, "content": provider_json(), "quota": True}

    def upstream(request):
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        owner = owners.get(token)
        path = request.url.path
        calls.append((request.method, path))
        if path == "/auth/v1/user":
            return httpx.Response(200, json={"id": owner}) if owner else httpx.Response(401)
        if path == "/v2/chat/completions":
            assert request.headers["api-subscription-key"] == "sarvam-fixture"
            payload = json.loads(request.content)
            format_spec = payload["response_format"]
            assert format_spec["type"] == "json_schema"
            assert format_spec["json_schema"]["strict"] is True
            assert set(format_spec["json_schema"]["schema"]["required"]) == {"milestones", "tasks"}
            content = payload["messages"][1]["content"].split("Goal and availability: ", 1)[1]
            capacity = json.loads(content)["available_minutes_by_date"]
            assert capacity == {f"2026-12-{day}": 60 for day in range(21, 27)}
            dates = format_spec["json_schema"]["schema"]["properties"]["tasks"]["required"]
            assert dates == list(capacity)
            if mock["sarvam_status"] == "timeout":
                raise httpx.ReadTimeout("fixture")
            return httpx.Response(mock["sarvam_status"], json={
                "choices": [{"message": {"content": mock["content"]}}],
            })
        assert request.headers["apikey"] == "public-fixture"
        if path == "/rest/v1/rpc/claim_generation":
            return httpx.Response(200, json=mock["quota"])
        if path == "/rest/v1/rpc/save_initial_plan":
            payload = json.loads(request.content)
            return httpx.Response(200, json=payload["goal_data"]["id"])
        table = path.rsplit("/", 1)[-1]
        if table == "profiles":
            return httpx.Response(200, json=[PROFILE])
        if request.method == "POST":
            row = json.loads(request.content)
            assert row["owner"] == owner
            row["id"] = str(uuid4())
            records[table][row["id"]] = row
            return httpx.Response(201, json=[row])
        assert request.url.params["owner"] == f"eq.{owner}"
        rows = [row for row in records[table].values() if row["owner"] == owner]
        for field in ("id", "goal_id"):
            if field in request.url.params:
                rows = [row for row in rows if row[field] == request.url.params[field][3:]]
        if request.method == "PATCH":
            for row in rows:
                row.update(json.loads(request.content))
        if request.method == "DELETE":
            for row in rows:
                del records[table][row["id"]]
        return httpx.Response(200, json=rows)

    with TestClient(app) as client:
        upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        app.state.http = upstream_client
        client.headers["Authorization"] = "Bearer user-a"
        yield client, calls, mock
        client.portal.call(upstream_client.aclose)


def test_health_and_authentication(application):
    client, calls, _ = application
    assert client.get("/health").json() == {"status": "ok"}
    assert client.post("/goals/generate", json=GOAL, headers={"Authorization": ""}).status_code == 401
    assert client.get("/goals", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert calls == [("GET", "/auth/v1/user")]


def test_manual_flow_with_no_sarvam_key_and_owner_scope(application, monkeypatch):
    client, calls, _ = application
    monkeypatch.delenv("SARVAM_API_KEY")
    assert client.post("/goals/generate", json=GOAL).status_code == 503
    goal = client.post("/goals", json=GOAL).json()
    task = {
        "goal_id": goal["id"], "title": "Review notes", "scheduled_date": "2026-12-21",
        "estimated_minutes": 20,
    }
    created = client.post("/tasks", json=task)
    assert created.status_code == 201
    path = f"/tasks/{created.json()['id']}"
    assert client.put(path, json={**task, "status": "completed"}).status_code == 200
    assert client.get("/tasks").json()[0]["status"] == "completed"
    stranger = {"Authorization": "Bearer user-b"}
    assert client.get(path, headers=stranger).status_code == 404
    assert client.put(path, headers=stranger, json=task).status_code == 404
    assert client.delete(path, headers=stranger).status_code == 404
    assert client.get(path).json()["title"] == "Review notes"
    assert client.delete(path).status_code == 204
    assert client.delete(f"/goals/{goal['id']}").status_code == 204
    assert all("/rpc/" not in path for _, path in calls)


def test_plan_preview_then_approval(application):
    client, calls, _ = application
    response = client.post("/goals/generate", json=GOAL)
    assert response.status_code == 200
    preview = response.json()
    assert len(preview["plan"]["tasks"]) == 6
    assert ("POST", "/rest/v1/rpc/save_initial_plan") not in calls
    assert client.get("/goals").json() == []
    assert client.post("/goals/approve", json=preview).json() == {"id": preview["id"]}
    assert calls[-1] == ("POST", "/rest/v1/rpc/save_initial_plan")


@pytest.mark.parametrize(("status", "content", "expected"), [
    (402, "", 402), (429, "", 429), ("timeout", "", 504), (200, "broken json", 502),
    (200, provider_json([{**PLAN["tasks"][0], "scheduled_date": "2026-12-27"}, *PLAN["tasks"][1:]]), 502),
    (200, provider_json(milestones=[{**PLAN["milestones"][0], "due_date": "2026-12-28"}]), 502),
    (200, provider_json([{**PLAN["tasks"][0], "title": "<task1_title>"}, *PLAN["tasks"][1:]]), 502),
])
def test_provider_failure_never_saves(application, status, content, expected):
    client, calls, mock = application
    mock.update(sarvam_status=status, content=content)
    assert client.post("/goals/generate", json=GOAL).status_code == expected
    # Invalid content gets one automatic retry (Day 2); HTTP errors and timeouts are not retried.
    retries = 2 if status == 200 else 1
    assert [path for method, path in calls if method == "POST"] == [
        "/rest/v1/rpc/claim_generation", *["/v2/chat/completions"] * retries,
    ]


def test_daily_quota_stops_provider_call(application):
    client, calls, mock = application
    mock["quota"] = False
    assert client.post("/goals/generate", json=GOAL).status_code == 429
    assert ("POST", "/v2/chat/completions") not in calls


def test_plan_caps_minutes_to_available_capacity(application):
    client, _, mock = application
    mock["content"] = provider_json([{**PLAN["tasks"][0], "estimated_minutes": 61}, *PLAN["tasks"][1:]])
    response = client.post("/goals/generate", json=GOAL)
    assert response.status_code == 200
    assert response.json()["plan"]["tasks"][0]["estimated_minutes"] == 60
