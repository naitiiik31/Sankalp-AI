# Build status

- Milestone: Day 3, v0.3 (built on top of `day-2-working` / `main`; local `git checkout -b day-3` was blocked by sandbox `.git` lock). Local tests, build, and API smoke checks pass. Tag `day-3-working` and hosted/live voice-to-DB steps are pending user execution.
- Run API from the root with `python -m uvicorn backend.main:app --port 8000`.
- Run web in `frontend` with `npm ci` and `npm run dev -- --port 5173 --strictPort`.
- Web routes: `/`, `/goals`, `/goals/new`, `/goals/:id`, `/planner` (now includes Recovery check-in), `/coach` (now uses `/coach/action` with previews/confirm/clarify/recovery), `/settings`.
- API: `GET /health`, `/profile`, `/goals`, `/tasks`, `POST /goals/generate`, `/goals/approve`, `/voice/transcribe`, `/voice/speak`, `/coach/chat`, plus Day 3: `POST /coach/action`, `GET/POST /check-ins`, `GET /schedule`, `GET /schedule/history`, `POST /schedule/propose`, `POST /schedule/{id}/approve`, `POST /schedule/{id}/reject`.
- Day 3 added: `supabase/migrations/202612270001_day_3_agent.sql`, `backend/scheduler.py`, `backend/agent.py`, `backend/tests/test_day3.py`, `frontend/src/recovery.jsx`.
- Day 3 changed: `backend/models.py` (optional `depends_on_task_id`), `backend/sarvam.py` (`Voice.plan_action`), `backend/main.py` (v0.3.0 + `agent_router`), `frontend/src/coach.jsx`, `frontend/src/main.jsx`, `frontend/src/style.css`.
- Migrations: `202612250001_day_1.sql`, `202612260001_day_2_gujarati.sql`, additive `202612270001_day_3_agent.sql` (adds `tasks.depends_on_task_id`, RLS-protected `check_ins`, `schedule_proposals`, `schedule_history`, and atomic `apply_schedule_proposal` RPC). Not yet applied to hosted Supabase.
- Server env: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SARVAM_API_KEY`, `SARVAM_MODEL`, `FRONTEND_ORIGIN`. Optional: `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `SARVAM_TTS_SPEAKER`.
- Web env: `VITE_API_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`.
- PASS `python -m pytest backend -q`: 51 tests (12 Day 1 + 27 Day 2 + 12 Day 3, mocked providers & in-memory DB). Day 3 covers: 90/120 booked + 45m missed no-overload fixture, zero availability, rest days, impossible deadline, completed preservation, dependencies & cycle detection, 3-day priority/deadline ranking, check-in ownership, propose/reject/approve/idempotency, stale & expired proposals, cross-user 404, `coach/action` preview/clarify/progress/reschedule without direct LLM mutation.
- PASS `npm run build` (in `frontend`): built cleanly in 7.31s. No new dependencies.
- PASS local FastAPI smoke check: `GET /health` 200; `/check-ins`, `/schedule`, `/schedule/history`, `POST /schedule/propose`, `POST /coach/action` all return 401 without sign-in.
- Live Sarvam credits used in this session: 0 (all Day 3 checks used deterministic logic and mocks).
- Pending user steps: (1) apply `202612260001_day_2_gujarati.sql` and `202612270001_day_3_agent.sql` to hosted Supabase; (2) run live Hindi voice-to-DB acceptance checks (create/confirm/complete task, reject, ambiguous name, "I missed three days; I have one hour tomorrow" reject/regenerate/approve) and verify persistence on reload; (3) create branch `day-3`, commit (excluding `.env.example`), tag `day-3-working`, and deploy.
- Known: `.env.example` contains uncommitted local secrets — keep it out of Git. Day 2 voice usage caps remain in memory.
- Next task: Day 4 awaits user approval. Do not start Day 4.
