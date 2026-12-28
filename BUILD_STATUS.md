# Build status

- Milestone: Day 4 + Accountability Buddy, v0.4 pushed to `main` and `day-4` at `356b185`. Local tests and production build pass. Tag `day-4-working` and hosted migrations/live checks are pending user execution.
- Run API from the root with `python -m uvicorn backend.main:app --port 8000 --reload`.
- Run web in `frontend` with `npm ci` and `npm run dev -- --port 5173 --strictPort`.
- Web routes: `/`, `/goals`, `/goals/new`, `/goals/:id`, `/planner` (Daily/Weekly + status filter + Recovery panel), `/coach`, `/insights`, `/focus`, `/buddy` (single-page dashboard + owner controls), `/buddy/invite/:token`, `/settings`.
- API: `GET /health`, `/profile`, `/goals`, `/tasks`, `POST /goals/generate`, `/goals/approve`, `/voice/transcribe`, `/voice/speak`, `/coach/chat`, `/coach/action`, `GET/POST /check-ins`, `GET /schedule`, `/schedule/history`, `POST /schedule/propose`, `/schedule/{id}/approve`, `/schedule/{id}/reject`, `GET /insights`, `/focus/sessions`, `/focus/active`, `POST /focus/sessions`, `/pause`, `/resume`, `/end`, plus `/buddy`, `/buddy/invite`, `/buddy/revoke`, `/buddy/settings`, `/buddy/accept`, `/buddy/connections`, `/buddy/dashboard/{owner_id}`, `/buddy/nudges`, `/buddy/nudges/evaluate`, `/buddy/nudges/{id}/dismiss`, `/buddy/messages`, `/buddy/messages/{id}/audio`.
- Added in v0.4 + Buddy: `backend/insights.py`, `backend/focus.py`, `backend/buddy.py`, `backend/tests/test_day4.py`, `backend/tests/test_buddy.py`, `frontend/src/theme.jsx`, `frontend/src/chart.js`, `frontend/src/weeklyChart.test.js`, `frontend/src/insights.jsx`, `frontend/src/focus.jsx`, `frontend/src/buddy.jsx`.
- Modified in v0.4 + Buddy: `backend/main.py`, `backend/store.py` (PostgREST 404 mapping), `frontend/index.html`, `frontend/src/forms.jsx`, `frontend/src/coach.jsx`, `frontend/src/main.jsx`, `frontend/src/style.css`.
- Migrations: `202612250001_day_1.sql`, `202612260001_day_2_gujarati.sql`, `202612270001_day_3_agent.sql` (applied on hosted Supabase); `202612280001_day_4_insights_focus.sql`, `202612280002_accountability_buddy.sql`, `202612280003_remove_buddy_pause.sql`, `202612280004_buddy_revoke_rls.sql` (apply in order on hosted Supabase).
- Server env: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SARVAM_API_KEY`, `SARVAM_MODEL`, `FRONTEND_ORIGIN`. Optional: `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `SARVAM_TTS_SPEAKER`.
- Web env: `VITE_API_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`.
- PASS `python -m pytest backend -q`: 70 tests (12 Day 1 + 28 Day 2 + 20 Day 3 + 5 Day 4 + 5 Accountability Buddy, mocked/in-memory). Covers insights sufficiency gate, focus lifecycle/restore/idempotency, hashed single-use invites, strict per-permission sharing (no global pause), missed-day nudge dedup, private voice notes, immediate revocation, and cross-user denial.
- PASS `node --test frontend/src/weeklyChart.test.js`: 1/1 passed.
- PASS `npm run build --prefix frontend`: 1759 modules transformed, built in 10.38s. No new dependencies.
- Live Sarvam credits used: 0 (insights, focus, and buddy are all deterministic / zero LLM calls).
- Pending user steps: (1) apply the four `20261228*` migrations in hosted Supabase SQL Editor; (2) verify `/insights`, `/focus`, and `/buddy` end-to-end in Light/Dark themes and mobile; (3) tag `day-4-working` and deploy.
- Known: `.env.example` contains uncommitted local secrets — keep it out of Git. Buddy voice notes are stored in RLS-protected Postgres (<=500 KB / 20s) for MVP.
- Next task: Day 5 awaits user approval. Do not start Day 5.
