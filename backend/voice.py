import hashlib
from collections import Counter, OrderedDict
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, StringConstraints

from .sarvam import Voice
from .store import Store, verified_store


Database = Annotated[Store, Depends(verified_store)]
Language = Literal[
    "Hinglish", "Hindi", "English", "Gujarati", "Marathi", "Bengali",
    "Tamil", "Telugu", "Kannada", "Malayalam", "Punjabi", "Odia",
]
AUDIO_TYPES = {"audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav", "audio/x-wav", "audio/aac"}
MAX_AUDIO_BYTES = 1_000_000  # ~20 s of compressed browser audio leaves ample headroom
LIMITS = {"chat": 40, "stt": 20, "tts": 20}  # per user per UTC day; global = 10x
router = APIRouter()
usage: Counter = Counter()
audio_cache: OrderedDict = OrderedDict()


def claim(kind: str, owner) -> None:
    day = datetime.now(timezone.utc).date()
    if usage[(day, kind, "global")] >= LIMITS[kind] * 10 or usage[(day, kind, owner)] >= LIMITS[kind]:
        raise HTTPException(429, "The daily voice coach limit has been reached. Try tomorrow; manual planning still works.")
    usage[(day, kind, "global")] += 1
    usage[(day, kind, owner)] += 1


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class Chat(BaseModel):
    language: Language = "Hinglish"
    messages: list[Message] = Field(min_length=1, max_length=8)


class Speech(BaseModel):
    language: Language = "Hinglish"
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=700)]


def voice(db: Store) -> Voice:
    engine = Voice(db.client)
    if not engine.key:
        raise HTTPException(503, "Sarvam is not configured, so the AI coach is unavailable. You can still plan manually.")
    return engine


@router.post("/voice/transcribe")
async def transcribe(request: Request, db: Database, language: Language = Query("Hinglish")):
    mime = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if mime not in AUDIO_TYPES:
        raise HTTPException(415, "Unsupported audio format. Record again in a current browser, or type.")
    if int(request.headers.get("content-length") or 0) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "The recording is too large. Keep it under 20 seconds.")
    audio = await request.body()
    if len(audio) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "The recording is too large. Keep it under 20 seconds.")
    if len(audio) < 1000:
        raise HTTPException(422, "The recording is empty or too short. Hold the button and speak.")
    engine = voice(db)
    claim("stt", db.owner)
    return await engine.transcribe(audio, mime, language)


@router.post("/voice/speak")
async def speak(speech: Speech, db: Database):
    key = (db.owner, speech.language, hashlib.sha256(speech.text.encode()).hexdigest())
    if key in audio_cache:
        audio_cache.move_to_end(key)
        return {"audio": audio_cache[key], "format": "wav", "cached": True}
    engine = voice(db)
    claim("tts", db.owner)
    audio = await engine.speak(speech.text, speech.language)
    audio_cache[key] = audio
    while len(audio_cache) > 200:
        audio_cache.popitem(last=False)
    return {"audio": audio, "format": "wav", "cached": False}


@router.post("/coach/chat")
async def coach_chat(chat: Chat, db: Database):
    if chat.messages[-1].role != "user":
        raise HTTPException(422, "Send a message to the coach.")
    engine = voice(db)
    profiles = await db.rows("profiles")
    goals = await db.rows("goals", select="title,due_date,status", status="eq.active")
    profile = profiles[0] if profiles else {}
    context = {
        "name": profile.get("name"), "daily_minutes": profile.get("daily_minutes"),
        "active_goals": [{"title": g["title"], "due": g["due_date"]} for g in goals[:5]],
    }
    claim("chat", db.owner)
    reply = await engine.chat([m.model_dump() for m in chat.messages[-6:]], chat.language, context)
    return {"reply": reply}
