# Build status

- Milestone: Day 5 / v0.5 & v1.0 release candidate (`main` & `day-5` at `3c8ddcf`). Feature freeze active. Local tests, build, secret scan, and auth probes pass. Tag `v1.0-hackathon` and deployed HTTPS E2E await user approval.
- Run API from root: `python -m uvicorn backend.main:app --port 8000 --reload`.
- Run web in `frontend`: `npm ci` then `npm run dev -- --port 5173 --strictPort`.
- Web routes: `/`, `/goals`, `/goals/new`, `/goals/:id`, `/planner` (Energy Check-in + Recovery + Daily/Weekly + filter), `/coach` (12 languages), `/insights`, `/focus`, `/buddy` (single-page dashboard + voice/text chat), `/buddy/invite/:token`, `/settings`.
- API: `/health`, `/profile`, `/goals`, `/tasks`, `/goals/generate`, `/goals/approve`, `/voice/transcribe`, `/voice/speak`, `/coach/chat`, `/coach/action`, `/check-ins`, `/schedule`, `/schedule/history`, `/schedule/propose`, `/schedule/energy-propose`, `/schedule/{id}/approve`, `/schedule/{id}/reject`, `/insights`, `/focus/*`, `/buddy/*` (incl. `/buddy/chat`, `/buddy/chat/{peer_id}`), `/achievements`, `/achievements/evaluate`, `/energy/today`, `/energy/history`.
- Migrations (10 total, run in order): `202612250001_day_1.sql`, `202612260001_day_2_gujarati.sql`, `202612270001_day_3_agent.sql`, `202612280001_day_4_insights_focus.sql`, `202612280002_accountability_buddy.sql`, `202612280003_remove_buddy_pause.sql`, `202612280004_buddy_revoke_rls.sql`, `202612290001_buddy_text_chat.sql`, `202612290002_celebrations_and_energy.sql`, `202612290003_multilingual_languages.sql`.
- Server env: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SARVAM_API_KEY`, `SARVAM_MODEL`, `FRONTEND_ORIGIN`. Optional: `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `SARVAM_TTS_SPEAKER`.
- Web env: `VITE_API_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`.
- Languages: 4 live-verified (`Hinglish`, `Hindi`, `English`, `Gujarati`) + 8 newly configured & mock-verified (`Marathi`, `Bengali`, `Tamil`, `Telugu`, `Kannada`, `Malayalam`, `Punjabi`, `Odia`). Models: `sarvam-105b`, `saaras:v4`, `bulbul:v3` (`shubh`).
- Day 5 hardening fixes included (`826604d`): PostgREST `on_conflict=owner,check_in_date` on energy upserts and `on_conflict=owner,milestone_key` + `resolution=ignore-duplicates` on achievements.
- PASS `python -m pytest backend -q`: 104 passed, 1 warning (4.00s, mocked providers / in-memory DB).
- PASS `node --test frontend/src/weeklyChart.test.js`: 1/1 passed.
- PASS `npm run build --prefix frontend`: 1761 modules, built in 10.05s (harmless Vite >500 kB chunk-size notice).
- PASS tracked-file secret scan (`git grep`): `SECRET_SCAN=CLEAN`.
- Pending user steps: (1) apply pending `20261228*` and `20261229*` migrations in hosted Supabase SQL Editor; (2) disable **Confirm email** in Supabase Dashboard if desired for instant judge signup; (3) deploy backend (Render) + frontend (Vercel) and run one live private-window HTTPS E2E check; (4) record 2–3 min demo video; (5) approve tagging `v1.0-hackathon` and final submission.
- Known: `.env.example` contains uncommitted local secrets — keep out of Git. Voice caps live in memory. Buddy voice notes use RLS-protected Postgres (<=500 KB / 20s). Missed-day nudges evaluate on demand. 8 new languages not yet live-tested against paid Sarvam endpoints.
- Next task: Awaiting user approval for `v1.0-hackathon` tag & final submission.
