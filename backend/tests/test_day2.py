"""Day 2 voice coach tests. Every Sarvam response here is a mock, not a live integration."""
import base64
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import voice
from backend.main import app

AUDIO = b"\x1aE\xdf\xa3" + b"\0" * 4000
WAV = base64.b64encode(b"RIFF fixture audio").decode()


@pytest.fixture
def coach(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "public-fixture")
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-fixture")
    voice.usage.clear()
    voice.audio_cache.clear()
    mock = {"status": 200, "calls": [], "bodies": []}

    def upstream(request):
        path = request.url.path
        if path == "/auth/v1/user":
            return httpx.Response(200, json={"id": "6f1c2f1e-2d0a-4b5e-9d55-1b9a6e0c1a01"})
        if path.startswith("/rest/v1/"):
            table = path.rsplit("/", 1)[-1]
            rows = {"profiles": [{"name": "Asha", "daily_minutes": 60}],
                    "goals": [{"title": "Learn Python", "due_date": "2027-01-05", "status": "active"}]}
            return httpx.Response(200, json=rows.get(table, []))
        assert request.headers["api-subscription-key"] == "sarvam-fixture"
        mock["calls"].append(path)
        mock["bodies"].append(request.content)
        if mock["status"] == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if mock["status"] != 200:
            return httpx.Response(mock["status"], json={"error": "fixture"})
        if path == "/speech-to-text":
            return httpx.Response(200, json={"transcript": " Mujhe Python seekhna hai ", "language_code": "hi-IN"})
        if path == "/text-to-speech":
            return httpx.Response(200, json={"request_id": "r", "audios": [WAV]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "<think>plan</think>Aaj 20 minute Python basics karo."}}]})

    with TestClient(app) as client:
        upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        app.state.http = upstream_client
        client.headers["Authorization"] = "Bearer user-a"
        yield client, mock
        client.portal.call(upstream_client.aclose)


def test_routes_require_sign_in(coach):
    client, mock = coach
    headers = {"Authorization": ""}
    assert client.post("/coach/chat", json={"messages": [{"role": "user", "content": "hi"}]}, headers=headers).status_code == 401
    assert client.post("/voice/speak", json={"text": "hi"}, headers=headers).status_code == 401
    assert client.post("/voice/transcribe", content=AUDIO, headers={**headers, "Content-Type": "audio/webm"}).status_code == 401
    assert mock["calls"] == []


def test_transcribe_uses_roman_translit_for_hinglish(coach):
    client, mock = coach
    response = client.post("/voice/transcribe?language=Hinglish", content=AUDIO, headers={"Content-Type": "audio/webm;codecs=opus"})
    assert response.status_code == 200
    assert response.json()["transcript"] == "Mujhe Python seekhna hai"
    body = mock["bodies"][0]
    assert b'name="mode"\r\n\r\ntranslit' in body and b"saaras:v4" in body and b"hi-IN" in body


def test_gujarati_uses_gu_in_for_stt_and_tts(coach):
    client, mock = coach
    assert client.post("/voice/transcribe?language=Gujarati", content=AUDIO, headers={"Content-Type": "audio/webm"}).status_code == 200
    assert b"gu-IN" in mock["bodies"][0] and b'name="mode"\r\n\r\ntranscribe' in mock["bodies"][0]
    assert client.post("/voice/speak", json={"language": "Gujarati", "text": "Kem cho"}).status_code == 200
    assert json.loads(mock["bodies"][1])["language_code"] == "gu-IN"
    chat = client.post("/coach/chat", json={"language": "Gujarati", "messages": [{"role": "user", "content": "hi"}]})
    assert chat.status_code == 200 and "Gujarati" in json.loads(mock["bodies"][2])["messages"][0]["content"]
    assert client.post("/voice/speak", json={"language": "Klingon", "text": "x"}).status_code == 422


@pytest.mark.parametrize("mime,content,status", [
    ("audio/flac-x", AUDIO, 415), ("text/plain", AUDIO, 415),
    ("audio/webm", b"tiny", 422), ("audio/webm", b"\0" * 1_000_001, 413),
], ids=["type", "text", "short", "large"])
def test_invalid_audio_is_rejected_before_provider(coach, mime, content, status):
    client, mock = coach
    assert client.post("/voice/transcribe", content=content, headers={"Content-Type": mime}).status_code == status
    assert mock["calls"] == []


@pytest.mark.parametrize("status,expected", [(402, 402), (429, 429), (500, 502), (400, 422), ("timeout", 504)])
def test_provider_failures_are_readable(coach, status, expected):
    client, mock = coach
    mock["status"] = status
    stt = client.post("/voice/transcribe", content=AUDIO, headers={"Content-Type": "audio/webm"})
    tts = client.post("/voice/speak", json={"text": "Namaste"})
    chat = client.post("/coach/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    for response in (stt, tts, chat):
        assert response.status_code == expected
        assert "Sarvam" in response.json()["detail"]


def test_missing_key_blocks_ai_but_not_app(coach, monkeypatch):
    client, mock = coach
    monkeypatch.setenv("SARVAM_API_KEY", "")
    assert client.post("/voice/speak", json={"text": "Namaste"}).status_code == 503
    assert client.get("/health").status_code == 200
    assert mock["calls"] == []


def test_chat_strips_reasoning_and_limits_context(coach):
    client, mock = coach
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(7)]
    response = client.post("/coach/chat", json={"language": "English", "messages": history})
    assert response.json() == {"reply": "Aaj 20 minute Python basics karo."}
    sent = json.loads(mock["bodies"][0])
    assert len(sent["messages"]) == 7 and "Learn Python" in sent["messages"][0]["content"]
    assert client.post("/coach/chat", json={"messages": history[:2]}).status_code == 422
    assert client.post("/coach/chat", json={"messages": [{"role": "user", "content": "x"}] * 9}).status_code == 422


def test_speech_is_cached_per_user_and_capped(coach):
    client, mock = coach
    first = client.post("/voice/speak", json={"language": "Hindi", "text": "Namaste"}).json()
    second = client.post("/voice/speak", json={"language": "Hindi", "text": "Namaste"}).json()
    assert first["audio"] == WAV and second["cached"] is True and len(mock["calls"]) == 1
    sent = json.loads(mock["bodies"][0])
    assert sent["model"] == "bulbul:v3" and sent["speaker"] == "shubh" and sent["language_code"] == "hi-IN"
    assert client.post("/voice/speak", json={"text": "x" * 701}).status_code == 422


def test_daily_usage_cap(coach):
    client, mock = coach
    for i in range(voice.LIMITS["tts"]):
        assert client.post("/voice/speak", json={"text": f"t{i}"}).status_code == 200
    assert client.post("/voice/speak", json={"text": "over"}).status_code == 429
    assert len(mock["calls"]) == voice.LIMITS["tts"]


def _plan_client(responses):
    from datetime import date
    from backend.models import Goal, Profile
    from backend.sarvam import Sarvam, availability
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return responses.pop(0)
    goal = Goal(title="Learn Python", start_date=date(2026, 12, 28), due_date=date(2027, 1, 3), daily_minutes=60)
    profile = Profile(name="Asha", language="Gujarati", timezone="Asia/Kolkata", daily_minutes=60, rest_days=[6])
    capacity = availability(goal, profile, [])
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Sarvam(client), goal, profile, capacity, sent


def _english_plan(capacity, title="Install Python"):
    return json.dumps({
        "milestones": [{"title": "Basics done", "due_date": "2027-01-02", "estimated_minutes": 120}],
        "tasks": {d.isoformat(): {"title": title, "estimated_minutes": 30, "priority": "medium"} for d in capacity},
    })


def _reply(content):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def test_gujarati_plan_is_planned_in_english_then_translated(monkeypatch):
    import asyncio
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-fixture")
    sarvam, goal, profile, capacity, sent = _plan_client([])
    n = 1 + len(capacity)
    responses = [_reply(_english_plan(capacity)), _reply(json.dumps({"titles": ["પાયથન શીખો"] * n}))]
    sarvam.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: (sent.append(json.loads(r.content)), responses.pop(0))[1]))
    plan = asyncio.run(sarvam.generate(goal, profile, capacity))
    assert "English" in sent[0]["messages"][0]["content"]
    assert sent[1]["response_format"]["json_schema"]["schema"]["properties"]["titles"]["minItems"] == n
    assert all(t.title == "પાયથન શીખો" for t in [*plan.milestones, *plan.tasks])


@pytest.mark.parametrize("bad", [httpx.Response(500), _reply('{"titles": ["one"]}'), _reply('{"titles": ' + json.dumps(["..."] * 7) + '}')])
def test_failed_translation_keeps_valid_english_plan(monkeypatch, bad):
    import asyncio
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-fixture")
    sarvam, goal, profile, capacity, sent = _plan_client([])
    responses = [_reply(_english_plan(capacity)), bad]
    sarvam.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: responses.pop(0)))
    plan = asyncio.run(sarvam.generate(goal, profile, capacity))
    assert plan.tasks[0].title == "Install Python"


def test_dot_placeholder_titles_are_rejected(monkeypatch):
    import asyncio
    from fastapi import HTTPException
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-fixture")
    sarvam, goal, profile, capacity, sent = _plan_client([])
    responses = [_reply(_english_plan(capacity, title="..."))] * 2
    sarvam.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: responses.pop(0)))
    with pytest.raises(HTTPException) as failure:
        asyncio.run(sarvam.generate(goal, profile, capacity))
    assert failure.value.status_code == 502


def test_invalid_plan_is_retried_once(monkeypatch):
    import asyncio
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-fixture")
    sarvam, goal, profile, capacity, sent = _plan_client([])
    profile = profile.model_copy(update={"language": "English"})
    responses = [_reply(_english_plan(capacity, title="...")), _reply(_english_plan(capacity))]
    sarvam.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: responses.pop(0)))
    assert asyncio.run(sarvam.generate(goal, profile, capacity)).tasks[0].title == "Install Python"


@pytest.mark.parametrize("title", ["...", "Task 1", "Milestone 2", "step", "—"])
def test_placeholder_titles_fail_validation(title):
    from pydantic import ValidationError
    from backend.models import TaskDraft
    with pytest.raises(ValidationError):
        TaskDraft(title=title, estimated_minutes=30, priority="low")


def test_speak_rejects_empty_audio_payload(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "public-fixture")
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-fixture")
    voice.usage.clear()
    voice.audio_cache.clear()

    def upstream(request):
        if request.url.path == "/auth/v1/user":
            return httpx.Response(200, json={"id": "6f1c2f1e-2d0a-4b5e-9d55-1b9a6e0c1a01"})
        if request.url.path == "/text-to-speech":
            return httpx.Response(200, json={"request_id": "r", "audios": [""]})
        return httpx.Response(404)

    with TestClient(app) as client:
        upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        app.state.http = upstream_client
        res = client.post(
            "/voice/speak",
            json={"language": "Hindi", "text": "Namaste"},
            headers={"Authorization": "Bearer user-a"},
        )
        client.portal.call(upstream_client.aclose)
    assert res.status_code == 502
    assert "invalid response" in res.json()["detail"].lower()