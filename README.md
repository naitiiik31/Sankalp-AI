# Sankalp AI

Day 1 goal planner with Supabase accounts, manual goal and task tracking, and a Sarvam first-week preview with explicit approval.

## Setup

Use Node 22.12+ and Python 3.11+. Create a Supabase project or run `supabase start` with the Supabase CLI and Docker from the repository root. Apply [the migration](supabase/migrations/202612250001_day_1.sql) in the hosted project's SQL Editor, or run `supabase migration up --local` for the local stack. Enable email/password authentication. Set the Supabase Site URL and allowed redirect URL to `http://localhost:5173` for local testing. With email confirmation enabled, follow the verification email before signing in. Local Supabase captures verification messages in its local mail UI.

Copy `.env.example` to `.env`, then fill in `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` (the local CLI's public anon key also works). Set `SARVAM_API_KEY` for live generation. Manual planning requires Supabase and works without a Sarvam key. The default model is `sarvam-105b` on the [Sarvam v2 chat endpoint](https://docs.sarvam.ai/api-reference/chat/chat-completions-v2). The API reserves at most three calls per account and 15 globally per UTC day. Reservations include failed provider requests.

Run from the repository root in two terminals:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000
```

```powershell
cd frontend
npm ci
npm run dev -- --port 5173 --strictPort
```

Open `http://localhost:5173`. API health is at `http://localhost:8000/health`. On macOS/Linux use `.venv/bin/python` for the Python commands.

## Day 1 checks

- Run `python -m pytest backend` from the root using the virtual environment, then `npm run build` in `frontend`.
- Create two test accounts. Onboard, sign out, sign back in, and create a manual goal and task. Mark the task done, reload and verify the state. Edit and delete the test records.
- With Sunday selected as a rest day and 60 available minutes/day, generate a goal spanning at least seven days. Verify each listed date and its minutes. Check goals and tasks are unchanged before approval. Approve, reload, and verify the new goal, milestones, and tasks.
- Restart the backend with `SARVAM_API_KEY` unset or empty. Check manual task creation and the generation error, then restore the key and restart.
- Use account B's token to GET and PUT account A's task ID through `/tasks/{id}`. Expect 404. Verify Supabase RLS also hides account A's row from account B through the Data API.
- Review the browser console on desktop and mobile widths. Record the final result in [BUILD_STATUS.md](BUILD_STATUS.md).

## Day 2 voice coach

- Open `/coach`. Pick Hinglish, Hindi, English or Gujarati, then type or hold **Hold to talk** (20-second cap; needs HTTPS or localhost). Review and edit the transcript before **Send**. Audio is generated only when you press **Play**. **Use as goal** opens the goal form prefilled.
- API: `POST /voice/transcribe` (raw audio body, `?language=`), `POST /voice/speak`, `POST /coach/chat`. All require sign-in. The server keeps the Sarvam key.
- Defaults: STT `saaras:v4` (`translit` mode gives Roman-script Hinglish), TTS `bulbul:v3` speaker `shubh`, chat `SARVAM_MODEL`. Optional overrides: `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `SARVAM_TTS_SPEAKER`.
- Per-user daily caps (40 chat, 20 STT, 20 TTS; 10x globally) are kept in memory and reset when the API restarts.
- Gujarati needs migration `supabase/migrations/202612260001_day_2_gujarati.sql` in the hosted SQL Editor before a Gujarati profile can be saved.
- Hindi and Gujarati plans: the goal is planned from an English copy, then titles are translated back. If translation fails, the English plan is shown. Invalid plan JSON gets one automatic retry.

## Deployment

Use Render with the repository root, build command `pip install -r backend/requirements.txt` and start command `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`. Configure `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SARVAM_API_KEY`, `SARVAM_MODEL` and `FRONTEND_ORIGIN` there. Link Vercel to the `frontend` directory using Vite and set `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY` and `VITE_API_URL` to the corresponding public values. Add the Vercel HTTPS origin in Supabase Auth. Verify the deployed login, API requests, and release checks before tagging.

The Supabase publishable key is intended for the browser. Keep the Sarvam key server-side and out of Git.
