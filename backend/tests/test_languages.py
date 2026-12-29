"""Multilingual coaching language tests (all 12 configured languages; mocked Sarvam transport)."""
import base64
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import voice
from backend.main import app
from backend.models import Profile
from backend.sarvam import NATIVE_SCRIPTS, VOICE_LANGUAGES

EXPECTED = {
    "Hinglish": ("hi-IN", "translit"),
    "Hindi": ("hi-IN", "transcribe"),
    "English": ("en-IN", "transcribe"),
    "Gujarati": ("gu-IN", "transcribe"),
    "Marathi": ("mr-IN", "transcribe"),
    "Bengali": ("bn-IN", "transcribe"),
    "Tamil": ("ta-IN", "transcribe"),
    "Telugu": ("te-IN", "transcribe"),
    "Kannada": ("kn-IN", "transcribe"),
    "Malayalam": ("ml-IN", "transcribe"),
    "Punjabi": ("pa-IN", "transcribe"),
    "Odia": ("od-IN", "transcribe"),
}
AUDIO = b"\x1aE\xdf\xa3" + b"\0" * 4000
WAV = base64.b64encode(b"RIFF fixture audio").decode()


@pytest.mark.parametrize("language,expected", EXPECTED.items())
def test_language_config_and_profile_validation(language, expected):
    code, mode = expected
    assert VOICE_LANGUAGES[language]["code"] == code
    assert VOICE_LANGUAGES[language]["mode"] == mode
    profile = Profile(name="Asha", language=language, timezone="Asia/Kolkata", daily_minutes=60, rest_days=[6])
    assert profile.language == language
    if language not in ("Hinglish", "English"):
        assert language in NATIVE_SCRIPTS


def test_unsupported_language_rejected_without_fallback():
    with pytest.raises(ValidationError):
        Profile(name="Asha", language="Klingon", timezone="Asia/Kolkata", daily_minutes=60, rest_days=[6])


@pytest.mark.parametrize("language,expected", EXPECTED.items())
def test_stt_tts_and_chat_send_exact_language_code(monkeypatch, language, expected):
    code, mode = expected
    monkeypatch.setenv("SUPABASE_URL", "https://supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "public-fixture")
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-fixture")
    voice.usage.clear()
    voice.audio_cache.clear()
    captured = {}

    def upstream(request: httpx.Request):
        path = request.url.path
        if path == "/auth/v1/user":
            return httpx.Response(200, json={"id": "6f1c2f1e-2d0a-4b5e-9d55-1b9a6e0c1a01"})
        if path.startswith("/rest/v1/"):
            return httpx.Response(200, json=[])
        if path == "/speech-to-text":
            captured["stt"] = request.content.decode("latin1")
            return httpx.Response(200, json={"transcript": "Test transcript", "language_code": code})
        if path == "/text-to-speech":
            captured["tts"] = json.loads(request.content)
            return httpx.Response(200, json={"request_id": "r", "audios": [WAV]})
        if path == "/v2/chat/completions":
            captured["chat"] = json.loads(request.content)
            return httpx.Response(200, json={"choices": [{"message": {"content": "Reply ok."}}]})
        return httpx.Response(404)

    with TestClient(app) as client:
        upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        app.state.http = upstream_client
        headers = {"Authorization": "Bearer user-a"}

        stt = client.post(
            f"/voice/transcribe?language={language}",
            content=AUDIO,
            headers={**headers, "Content-Type": "audio/webm"},
        )
        assert stt.status_code == 200
        assert code in captured["stt"] and mode in captured["stt"]

        tts = client.post("/voice/speak", json={"language": language, "text": "Hello"}, headers=headers)
        assert tts.status_code == 200
        assert captured["tts"]["language_code"] == code

        chat = client.post(
            "/coach/chat",
            json={"language": language, "messages": [{"role": "user", "content": "Hello"}]},
            headers=headers,
        )
        assert chat.status_code == 200
        assert VOICE_LANGUAGES[language]["style"] in captured["chat"]["messages"][0]["content"]
        client.portal.call(upstream_client.aclose)
