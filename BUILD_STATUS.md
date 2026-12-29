# Build status

- Milestone: Day 5 / v1.0 release candidate (`main` & `day-5` at `6874e2b`). Feature freeze active. Local tests, build, secret scan, and auth probes pass. Live deployed E2E, demo video, and tag `v1.0-hackathon` await user execution/approval.
- Run API from root: `python -m uvicorn backend.main:app --port 8000 --reload`.
- Run web in `frontend`: `npm ci` then `npm run dev -- --port 5173 --strictPort`.
- Web routes: `/`, `/goals`, `/goals/new`, `/goals/:id`, `/planner`, `/coach`, `/insights`, `/focus`, `/buddy`, `/buddy/invite/:token`, `/settings`.
- API: `GET /health`, `/profile`, `/goals`, `/tasks`, `POST /goals/generate`, `/goals/approve`, `/voice/transcribe`, `/voice/speak`, `/coach/chat`, `/coach/action`, `GET/POST /check-ins`, `GET /schedule`, `/schedule/history`, `POST /schedule/propose`, `/schedule/{id}/approve`, `/schedule/{id}/reject`, `GET /insights`, `/focus/sessions`, `/focus/active`, `POST /focus/sessions`, `/pause`, `/resume`, `/end`, `/buddy`, `/buddy/invite`, `/buddy/revoke`, `/buddy/settings`, `/buddy/accept`, `/buddy/connections`, `/buddy/dashboard/{owner_id}`, `/buddy/nudges`, `/buddy/nudges/evaluate`, `/buddy/nudges/{id}/dismiss`, `/buddy/messages`, `/buddy/messages/{id}/audio`, `/buddy/chat`, `/buddy/chat/{peer_id}`.
- Migrations (8 total, run in order): `202612250001_day_1.sql`, `202612260001_day_2_gujarati.sql`, `202612270001_day_3_agent.sql`, `202612280001_day_4_insights_focus.sql`, `202612280002_accountability_buddy.sql`, `202612280003_remove_buddy_pause.sql`, `202612280004_buddy_revoke_rls.sql`, `202612290001_buddy_text_chat.sql`.
- Server env: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SARVAM_API_KEY`, `SARVAM_MODEL`, `FRONTEND_ORIGIN`. Optional: `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `SARVAM_TTS_SPEAKER`.
- Web env: `VITE_API_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`.
- Models verified earlier: chat `sarvam-105b`, STT `saaras:v4` (`translit` Hinglish / `transcribe` Hindi, English, Gujarati), TTS `bulbul:v3` (`shubh`). Insights, focus, and buddy use 0 AI credits.
- PASS `python -m pytest backend -q`: 71 passed, 1 warning (8.71s, mocked providers / in-memory DB).
- PASS `node --test frontend/src/weeklyChart.test.js`: 1/1 passed.
- PASS `npm run build --prefix frontend`: 1759 modules, built in 14.99s.
- PASS live FastAPI auth probe: `GET /health` 200; `/profile`, `/goals`, `/tasks`, `/check-ins`, `/schedule`, `/insights`, `/focus/active`, `/buddy`, `/buddy/connections`, `/buddy/chat/{peer_id}` all 401 without JWT.
- PASS tracked-file secret scan (`git grep`): `SECRET_SCAN=CLEAN`.
- Live Sarvam credits used in Day 5 hardening: 0.
- Pending user steps before submission (deadline 30 Dec 00:00 IST, aim before 9 PM IST 29 Dec): (1) ensure all `20261228*` and `202612290001_buddy_text_chat.sql` migrations are applied on hosted Supabase; (2) disable **Confirm email** in Supabase Dashboard if desired for judge signup; (3) deploy backend (Render) + frontend (Vercel) and run one live private-window E2E check; (4) record 2–3 min demo video; (5) approve tagging `v1.0-hackathon` and final submission.
- Known: `.env.example` contains uncommitted local secrets — keep out of Git. Voice daily usage caps live in memory (reset on restart). Buddy voice notes use RLS-protected Postgres (<=500 KB / 20s) for MVP. Missed-day nudges evaluate on demand.
- Next task: Awaiting user review & approval for `v1.0-hackathon` tag / final submission. Feature freeze active — do not add new features.
