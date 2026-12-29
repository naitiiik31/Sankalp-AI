# Sankalp AI

**Your voice-first, multilingual accountability partner that turns goals into realistic plans, recovers smoothly when life interrupts, and keeps you consistent without guilt or chaos.**

[![Version](https://img.shields.io/badge/release-v0.5%20%2F%20v1.0--rc-4f46e5.svg)](#)
[![Track](https://img.shields.io/badge/Sarvam%20Hackathon-Stop%20Procrastinating-7c3aed.svg)](#)
[![Backend Tests](https://img.shields.io/badge/pytest-104%20passed-059669.svg)](#verification)
[![Frontend](https://img.shields.io/badge/React%2019%20%2B%20Vite%207-build%20passing-0284c7.svg)](#verification)
[![Languages](https://img.shields.io/badge/languages-12%20Indian%20languages-f59e0b.svg)](#sarvam-ai-integration)

---

## Why Sankalp AI?

Most productivity apps fail for one reason: **the moment you miss a day, the entire plan breaks.** You end up staring at a wall of overdue tasks, feel overwhelmed, and stop opening the app.

**Sankalp AI** combines **Sarvam AI's multilingual speech and reasoning models** with a **deterministic Python scheduler** and **human-in-the-loop approval**. You can speak naturally in Hindi, Hinglish, English, or Gujarati — and Sankalp turns your intent into safe, explainable, conflict-free schedule updates that **never** mutate your database behind your back.

---

## Key Features

### 1. Multilingual Voice-First Coach (`/coach`)
- Tap **Record / Stop** (up to 20s, with countdown, `Esc` cancel, and clear **Idle → Recording → Processing → Transcript ready** states).
- Editable transcript preview before sending — nothing is sent or saved automatically.
- **Play / Pause / Resume / Replay** spoken responses using Bulbul TTS with client/server caching and **zero autoplay**.
- One-click **Use as goal** to prefill a goal plan straight from a voice message.
- Graceful fallback: if Sarvam is unreachable or unconfigured, manual planning continues working.

### 2. Safe Agentic Actions (`POST /coach/action`)
- Routes natural voice/text commands to typed, allowlisted intents:
  `create_goal`, `create_task`, `complete_task`, `view_progress`, `propose_reschedule`, or `chat`.
- **Ambiguity protection:** vague commands (e.g., *"Mera woh wala task complete kar do"*) never guess an arbitrary task — the backend requires a grounded match and asks for clarification with selectable candidate chips.
- **Preview before write:** every mutation requires explicit **Confirm**; **Reject** leaves the database completely unchanged.
- **Goal isolation:** recovery requests scoped to a specific goal include only that goal's pending tasks.

### 3. Deterministic Smart Recovery Scheduler (`backend/scheduler.py`)
- Reschedules missed-day or multi-day backlogs deterministically (zero LLM math!).
- Ranks tasks by **priority**, **deadline**, and **optional dependencies** (`tasks.depends_on_task_id`, with cycle detection).
- Strictly preserves **completed tasks**, **rest days**, **goal deadlines**, and **daily minute limits across goals**.
- Never silently drops tasks or extends deadlines — unplaceable items are listed in `unscheduled` with clear reasons.
- **Explainable proposals:** stores versioned, expiring snapshots with before/after dates, per-day capacity, and rationale.
- **Atomic, idempotent approval:** verifies ownership, pending status, expiry, snapshot freshness, and revalidates constraints inside Postgres (`apply_schedule_proposal` RPC) before applying and logging `schedule_history`.

### 4. Evidence-Based Insights (`/insights`, zero LLM calls)
- Daily completed vs scheduled counts and minutes (in the user's configured timezone).
- True completion rate (`completed / scheduled`, `No data` when 0 scheduled) and consecutive active-day **streak**.
- Overdue rates broken down by **goal**, **priority**, and **weekday** with explicit denominators.
- Recurring missed tasks, user-reported reasons from check-ins, and recent schedule changes.
- **Honesty gate:** pattern suggestions require at least **5 due tasks across 3 distinct days** — otherwise clearly reports insufficient data. Never fabricates history or diagnoses.

### 5. Focus Mode (`/focus`)
- Distraction-free, task-linked timer (default **25 min focus / 5 min break**, configurable).
- Persists actual timestamps and active elapsed seconds in Postgres (paused time excluded).
- Restores running/paused sessions on page refresh and deduplicates session end (`idempotent`).
- Never claims automatic task completion.

### 6. Accountability Buddy (`/buddy`)
- Invite one trusted friend using a **cryptographically random, single-use, 48-hour expiring link** (only the SHA-256 hash is stored in Postgres).
- **Unified single-page dashboard:** dynamically renders *only* the sections the owner explicitly enabled (**Today's tasks**, **Task completion status**, **Current streak**) — zero tabs and zero empty placeholders for disabled permissions.
- **Two-consecutive-missed-days nudges:** detects missed days in the owner's timezone (ignoring today and future tasks), deduplicated per `owner_id + trigger_date`.
- **Private voice encouragement notes & two-way text chat:** buddies can record, preview, discard/re-record, and send short voice notes (no Sarvam calls needed); owners play/pause/replay with zero autoplay. Accepted buddies can also exchange two-way text messages (`POST /buddy/chat`, `GET /buddy/chat/{peer_id}`) with Enter-to-send / Shift+Enter newline and strict active-link RLS.
- **Instant revocation:** revoking removes access immediately across backend endpoints and Supabase RLS policies, clears cached UI state, invalidates old tokens, and keeps all goals/tasks intact.

### 7. Task Completion Celebrations & Energy-Aware Smart Planner (v0.5)
- **Celebrations:** slide-in toast with varied non-repeating messages, subtle CSS confetti burst on milestones (`prefers-reduced-motion` safe), 9 idempotent milestone types (`first_task`, `daily_3`, `daily_5`, `first_full_day`, `streak_3/7/14/30`, `goal_completed`), and a real-data **Weekly Achievements** card on the Dashboard.
- **Energy-Aware Smart Planner:** daily **Low / Medium / High Energy** check-in with available-time presets (`15m / 30m / 1h / 2h / Custom`), persisted one-per-user-per-day with RLS (`on_conflict=owner,check_in_date`). Reuses the **single deterministic scheduler** to generate a human-approved adaptive proposal — never auto-overwrites your schedule.

### 8. Modern Productivity SaaS UI
- Complete **Light / Dark / System** theme system with zero initial flash (`localStorage` + `prefers-color-scheme`).
- Clean indigo/violet design tokens, Inter typography, Lucide icons, subtle motion respecting `prefers-reduced-motion`.
- Responsive desktop sidebar, mobile topbar, and scrollable bottom navigation.
- Daily & Weekly Planner views with inline capacity bars, status filter (`All` / `Pending` / `Overdue` / `Done`), and properly wrapped weekly task cards.

---

## Architecture

```mermaid
flowchart LR
  U["User (Web / Mobile)"] --> FE["React 19 + Vite Frontend"]
  FE -->|"JWT Bearer"| API["FastAPI Backend"]
  API -->|"STT / Chat / TTS"| SAR["Sarvam AI (Saaras v4 · sarvam-105b · Bulbul v3)"]
  API -->|"Typed Tool Router"| SCH["Deterministic Python Scheduler & Analytics"]
  API -->|"User JWT + RLS"| DB["Supabase (Auth + PostgreSQL)"]
  SCH --> DB
```

- **No LangGraph, Redis, RAG, or extra queues.** One clean, small, inspectable codebase.
- **Strict separation of concerns:** Sarvam handles language & speech; deterministic Python & PostgreSQL RPCs handle math, scheduling, analytics, and state integrity.

---

## Sarvam AI Integration

| Capability | Model / Setting | Details |
| --- | --- | --- |
| **Speech-to-Text** | `saaras:v4` | `translit` mode for Roman-script Hinglish; `transcribe` for Hindi, English, Gujarati, Marathi, Bengali, Tamil, Telugu, Kannada, Malayalam, Punjabi, and Odia. Capped at 20s / 1 MB. |
| **Chat & Intent Routing** | `sarvam-105b` | `reasoning_effort: low`, strict JSON schema for plan generation and allowlisted agent actions. |
| **Text-to-Speech** | `bulbul:v3` (`shubh`) | Explicit on-demand playback only (`hi-IN`, `en-IN`, `gu-IN`, `mr-IN`, `bn-IN`, `ta-IN`, `te-IN`, `kn-IN`, `ml-IN`, `pa-IN`, `od-IN`) with per-user caching. |
| **Insights / Focus / Buddy / Celebrations / Energy** | None (0 credits) | 100% deterministic backend logic and native browser `MediaRecorder`. |

> Hindi and Gujarati goal plans are generated from an English copy of the goal and translated back with a script check; if translation fails, the valid English plan is kept as a safe fallback.

---

## Security & Reliability by Design

- **Supabase Auth + Row Level Security (RLS)** on every user-owned table (`profiles`, `goals`, `milestones`, `tasks`, `check_ins`, `schedule_proposals`, `schedule_history`, `focus_sessions`, `accountability_buddies`, `buddy_share_settings`, `buddy_nudges`, `buddy_voice_messages`).
- **No service-role key** required or exposed; every backend call runs under the caller's verified JWT.
- **Sarvam API key stays server-side only** — never bundled into the browser.
- **Cryptographic invite security:** `secrets.token_urlsafe(32)`, SHA-256 hash stored only, single-use (nulled on accept/revoke), 48h expiry, self-invite rejected.
- **Per-user & global rate caps** on AI plan generation and voice routes.
- **Fail-safe UX:** missing key, 402 credits exhausted, 429 rate limit, timeout, or invalid audio produce clear errors while manual planning, tracking, insights, focus, and buddy features remain fully usable.

---

## Quick Start

**Prerequisites:** Node 22.12+, Python 3.11+, and a [Supabase](https://supabase.com) project (or local Supabase CLI + Docker).

### 1. Database Migrations
Run these SQL files **in order** in your Supabase SQL Editor (or `supabase migration up --local`):
1. [`202612250001_day_1.sql`](supabase/migrations/202612250001_day_1.sql) — core tables, RLS, quotas, `save_initial_plan` RPC
2. [`202612260001_day_2_gujarati.sql`](supabase/migrations/202612260001_day_2_gujarati.sql) — enables Gujarati profile language
3. [`202612270001_day_3_agent.sql`](supabase/migrations/202612270001_day_3_agent.sql) — task dependencies, check-ins, proposals, history, `apply_schedule_proposal` RPC
4. [`202612280001_day_4_insights_focus.sql`](supabase/migrations/202612280001_day_4_insights_focus.sql) — `focus_sessions` with RLS
5. [`202612280002_accountability_buddy.sql`](supabase/migrations/202612280002_accountability_buddy.sql) — buddy invites, privacy settings, nudges, voice messages, RPCs
6. [`202612280003_remove_buddy_pause.sql`](supabase/migrations/202612280003_remove_buddy_pause.sql) — removes legacy global pause column
7. [`202612280004_buddy_revoke_rls.sql`](supabase/migrations/202612280004_buddy_revoke_rls.sql) — enforces active accepted link in RLS for nudges & voice messages
8. [`202612290001_buddy_text_chat.sql`](supabase/migrations/202612290001_buddy_text_chat.sql) — Accountability Buddy two-way text chat with strict active-link RLS
9. [`202612290002_celebrations_and_energy.sql`](supabase/migrations/202612290002_celebrations_and_energy.sql) — idempotent `user_achievements` and daily `energy_check_ins` with RLS
10. [`202612290003_multilingual_languages.sql`](supabase/migrations/202612290003_multilingual_languages.sql) — expands `profiles.language` check to all 12 coaching languages

Enable **Email/Password auth** in Supabase and add `http://localhost:5173` to your allowed Redirect URLs. For instant signup without email confirmation, disable **Confirm email** in **Supabase Dashboard → Authentication → Providers → Email** (local CLI config sets `auth.email.enable_confirmations = false` in `supabase/config.toml`).

### 2. Environment Variables
Create a local `.env` in the repo root (and `frontend/.env` or root env) with:

- **Backend:** `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SARVAM_API_KEY`, `SARVAM_MODEL` (`sarvam-105b`), `FRONTEND_ORIGIN` (`http://localhost:5173`).
  Optional: `SARVAM_STT_MODEL` (`saaras:v4`), `SARVAM_TTS_MODEL` (`bulbul:v3`), `SARVAM_TTS_SPEAKER` (`shubh`).
- **Frontend:** `VITE_API_URL` (`http://localhost:8000`), `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`.

### 3. Run Locally

```powershell
# Terminal 1 — FastAPI Backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000 --reload
```

```powershell
# Terminal 2 — React + Vite Frontend
cd frontend
npm ci
npm run dev -- --port 5173 --strictPort
```

Open **http://localhost:5173** (API health: **http://localhost:8000/health**).
*(On macOS/Linux, replace `.\.venv\Scripts\python.exe` with `.venv/bin/python`.)*

---

## API Overview

| Group | Endpoints |
| --- | --- |
| **Core** | `GET /health`, `GET/PUT/DELETE /profile`, `GET/POST /goals`, `GET/PUT/DELETE /goals/{id}`, `GET/POST /tasks`, `GET/PUT/DELETE /tasks/{id}` |
| **AI Planning** | `POST /goals/generate`, `POST /goals/approve` |
| **Voice Coach** | `POST /voice/transcribe`, `POST /voice/speak`, `POST /coach/chat` |
| **Agent & Recovery** | `POST /coach/action`, `GET/POST /check-ins`, `GET /schedule`, `GET /schedule/history`, `POST /schedule/propose`, `POST /schedule/{id}/approve`, `POST /schedule/{id}/reject` |
| **Insights & Focus** | `GET /insights`, `GET /focus/sessions`, `GET /focus/active`, `POST /focus/sessions`, `POST /focus/sessions/{id}/pause`, `/resume`, `/end` |
| **Accountability Buddy** | `GET /buddy`, `POST /buddy/invite`, `POST /buddy/revoke`, `GET/PUT /buddy/settings`, `POST /buddy/accept`, `GET /buddy/connections`, `GET /buddy/dashboard/{owner_id}`, `GET /buddy/nudges`, `POST /buddy/nudges/evaluate`, `POST /buddy/nudges/{id}/dismiss`, `GET/POST /buddy/messages`, `GET /buddy/messages/{id}/audio`, `POST /buddy/chat`, `GET /buddy/chat/{peer_id}` |
| **Celebrations & Energy** | `GET /achievements`, `POST /achievements/evaluate`, `GET/PUT /energy/today`, `GET /energy/history`, `POST /schedule/energy-propose` |

All routes except `GET /health` require a valid Supabase Bearer JWT.

---

## Verification

Run the automated test suite and production build:

```powershell
python -m pytest backend -q
node --test frontend/src/weeklyChart.test.js
npm run build --prefix frontend
```

Current verified status (mocked providers / in-memory DB):
- **Backend (`pytest`):** `104 passed` (12 Day 1 + 28 Day 2 + 20 Day 3 + 5 Day 4 + 6 Accountability Buddy + 8 Day 5 Celebrations/Energy + 25 Multilingual)
- **Frontend unit test (`node --test`):** `1 passed` (weekly chart exact completion ratio)
- **Production build (`vite build`):** `PASS` (1761 modules transformed)

See [BUILD_STATUS.md](BUILD_STATUS.md) for the exact milestone log and pending manual checks.

---

## Deployment

- **Backend (Render):** repo root, build `pip install -r backend/requirements.txt`, start `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`. Set backend env vars and `FRONTEND_ORIGIN` to your Vercel HTTPS URL.
- **Frontend (Vercel):** root directory `frontend`, framework Vite. Set `VITE_API_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_PUBLISHABLE_KEY`. Add the Vercel HTTPS origin in Supabase Auth.
- Browser microphone access requires HTTPS or `localhost`.

---

## Honest Scope & Known Limitations

- Voice coach daily usage caps are kept in memory and reset on API restart.
- Accountability Buddy voice encouragement audio is stored in RLS-protected Postgres (`<= 500 KB` / 20s) for zero-setup MVP security; for production scale, it can move to a private Supabase Storage bucket with signed URLs.
- Missed-day nudge evaluation runs on demand (`POST /buddy/nudges/evaluate`) rather than via a background cron worker in the MVP.
- Automated test suites use mocked Sarvam and DB transports; live end-to-end provider checks are recorded separately in `BUILD_STATUS.md`.
