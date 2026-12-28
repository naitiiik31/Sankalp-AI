# Build status

- Milestone: Day 4, v0.4 (built on top of `main` at `8d6da83`). Local tests, build, and API smoke checks pass. Tag `day-4-working`, hosted migration, and live browser smoke are pending user execution.
- Run API from the root with `python -m uvicorn backend.main:app --port 8000`.
- Run web in `frontend` with `npm ci` and `npm run dev -- --port 5173 --strictPort`.
- Web routes: `/`, `/goals`, `/goals/new`, `/goals/:id`, `/planner` (Daily/Weekly + status filter + Recovery panel), `/coach`, `/insights` (Day 4 deterministic analytics), `/focus` (Day 4 P1 focus timer), `/settings`.
- API: `GET /health`, `/profile`, `/goals`, `/tasks`, `POST /goals/generate`, `/goals/approve`, `/voice/transcribe`, `/voice/speak`, `/coach/chat`, `/coach/action`, `GET/POST /check-ins`, `GET /schedule`, `/schedule/history`, `POST /schedule/propose`, `/schedule/{id}/approve`, `/schedule/{id}/reject`, plus Day 4: `GET /insights`, `GET /focus/sessions`, `GET /focus/active`, `POST /focus/sessions`, `POST /focus/sessions/{id}/pause`, `/resume`, `/end`.
- Day 4 added: `supabase/migrations/202612280001_day_4_insights_focus.sql`, `backend/insights.py`, `backend/focus.py`, `backend/tests/test_day4.py`, `frontend/src/insights.jsx`, `frontend/src/focus.jsx`.
- Day 4 changed: `backend/main.py` (v0.4.0 + `insights_router`, `focus_router`), `frontend/src/main.jsx` (Planner status filter + `/insights` & `/focus` nav/routes), `frontend/src/style.css`.
- Migrations: `202612250001_day_1.sql`, `202612260001_day_2_gujarati.sql`, `202612270001_day_3_agent.sql` (applied to hosted Supabase), plus additive `202612280001_day_4_insights_focus.sql` (`focus_sessions` with RLS — NOT yet applied to hosted Supabase).
- Server env: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SARVAM_API_KEY`, `SARVAM_MODEL`, `FRONTEND_ORIGIN`. Optional: `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `SARVAM_TTS_SPEAKER`.
- Web env: `VITE_API_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`.
- PASS `python -m pytest backend -q`: 65 tests (12 Day 1 + 28 Day 2 + 20 Day 3 + 5 Day 4, mocked/in-memory). Day 4 covers: empty/sparse sufficiency gate (<5 due tasks or <3 days), exact counts/denominators/streak/overdue breakdowns/recurring missed/reasons/suggestions, zero-LLM insights, focus start/pause/resume/restore/idempotent end/no auto-complete/409 duplicate/404 cross-user.
- PASS `node --test frontend/src/weeklyChart.test.js`: 1/1 passed.
- PASS `npm run build --prefix frontend`: 1758 modules, built in 13.39s. No new dependencies.
- Live Sarvam credits used in this session: 0 (all Day 4 features are deterministic / zero LLM calls).
- Pending user steps: (1) apply `202612280001_day_4_insights_focus.sql` to hosted Supabase; (2) verify `/insights` and `/focus` (start/pause/reload/resume/end) in the browser on desktop & mobile in Light/Dark themes; (3) commit/push Day 4 (keep `.env.example` and local PDF out of Git), tag `day-4-working`, and deploy.
- Known: `.env.example` contains uncommitted local secrets — keep it out of Git. Day 2 voice usage caps remain in memory.
- Next task: Day 5 awaits user approval. Do not start Day 5.
