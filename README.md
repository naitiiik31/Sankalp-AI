# Sankalp AI

Voice-first goal planner (v0.4). Day 1: Supabase accounts, manual goal and task tracking, and a Sarvam first-week plan preview with explicit approval. Day 2: a multilingual text and push-to-talk voice coach (Hinglish, Hindi, English, Gujarati). Day 3: agentic voice/text actions with preview/confirm, dated check-ins, and a deterministic missed-task recovery scheduler. Day 4: Light/Dark/System theme system, deterministic insights & procrastination patterns, focus mode timer, and Accountability Buddy with privacy controls, missed-day nudges, and voice encouragement notes.

## Setup

Use Node 22.12+ and Python 3.11+. Create a Supabase project or run `supabase start` with the Supabase CLI and Docker from the repository root. Apply the migrations in order in the hosted project's SQL Editor: [Day 1](supabase/migrations/202612250001_day_1.sql), [Day 2 Gujarati](supabase/migrations/202612260001_day_2_gujarati.sql), [Day 3 Agent](supabase/migrations/202612270001_day_3_agent.sql), [Day 4 Insights & Focus](supabase/migrations/202612280001_day_4_insights_focus.sql), [Accountability Buddy](supabase/migrations/202612280002_accountability_buddy.sql), [Remove Buddy Pause](supabase/migrations/202612280003_remove_buddy_pause.sql), then [Buddy Revoke RLS](supabase/migrations/202612280004_buddy_revoke_rls.sql). Or run `supabase migration up --local` for the local stack. Enable email/password authentication. Set the Supabase Site URL and allowed redirect URL to `http://localhost:5173` for local testing. With email confirmation enabled, follow the verification email before signing in. Local Supabase captures verification messages in its local mail UI.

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

Open `http://localhost:5173` (voice coach at `/coach`). API health is at `http://localhost:8000/health`. On macOS/Linux use `.venv/bin/python` for the Python commands.

## Day 1 checks

- Run `python -m pytest backend` from the root using the virtual environment, then `npm run build` in `frontend`.
- Create two test accounts. Onboard, sign out, sign back in, and create a manual goal and task. Mark the task done, reload and verify the state. Edit and delete the test records.
- With Sunday selected as a rest day and 60 available minutes/day, generate a goal spanning at least seven days. Verify each listed date and its minutes. Check goals and tasks are unchanged before approval. Approve, reload, and verify the new goal, milestones, and tasks.
- Restart the backend with `SARVAM_API_KEY` unset or empty. Check manual task creation and the generation error, then restore the key and restart.
- Use account B's token to GET and PUT account A's task ID through `/tasks/{id}`. Expect 404. Verify Supabase RLS also hides account A's row from account B through the Data API.
- Review the browser console on desktop and mobile widths. Record the final result in [BUILD_STATUS.md](BUILD_STATUS.md).

## Day 2 voice coach

- Open `/coach`. Pick Hinglish, Hindi, English or Gujarati, then type, or tap **Tap to record** and tap again to stop. Recording stops and sends by itself at 20 seconds with a visible countdown, and **Cancel** discards it (needs HTTPS or localhost). Review and edit the transcript before **Send**. Audio is generated only when you press **Play**. **Use as goal** opens the goal form prefilled.
- API: `POST /voice/transcribe` (raw audio body, `?language=`), `POST /voice/speak`, `POST /coach/chat`. All require sign-in. The server keeps the Sarvam key.
- Defaults: STT `saaras:v4` (`translit` mode gives Roman-script Hinglish), TTS `bulbul:v3` speaker `shubh`, chat `SARVAM_MODEL`. Optional overrides: `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `SARVAM_TTS_SPEAKER`.
- Per-user daily caps (40 chat, 20 STT, 20 TTS; 10x globally) are kept in memory and reset when the API restarts.
- Gujarati needs the Day 2 migration before a Gujarati profile can be saved. The coach's language picker works without it.
- Hindi and Gujarati plans: the goal is planned from an English copy, then titles are translated back. If translation fails, the English plan is shown. Invalid plan JSON gets one automatic retry.

## Day 2 checks

- Run `python -m pytest backend` (39 tests) and `npm run build` in `frontend`.
- On `/coach`, tap the mic, speak a Hindi goal and tap again (or wait for the 20-second auto-stop). Edit the transcript, press **Send**, then **Play**. Use **Use as goal**, generate and approve the plan, then reload and confirm it persists. Repeat in Hinglish, English and Gujarati.
- Deny microphone permission, then check the error and that typing still works. Restart the API with an invalid `SARVAM_API_KEY` and check that STT, chat and Play show readable errors while the planner works.
- At a narrow mobile width, confirm the coach is readable and that typing or refreshing never generates audio. Recheck the Day 1 create/complete/refresh path. Record results in [BUILD_STATUS.md](BUILD_STATUS.md).

## Day 3 agent & recovery

- `/coach` uses `POST /coach/action` to route voice/text commands to allowlisted intents: `create_goal`, `create_task`, `complete_task`, `view_progress`, `propose_reschedule`, or `chat`.
- All writes return a **preview** first and require explicit **Confirm** (no direct LLM database mutations). Ambiguous task/goal matches return clarification choices. **Reject** leaves your data unchanged.
- `/planner` includes a **Recovery check-in** panel (works even if Sarvam is unavailable) to log a dated check-in (reason, tomorrow’s available minutes) and generate an explainable recovery plan.
- The deterministic Python scheduler (`backend/scheduler.py`) ranks missed tasks by priority, deadline, and optional dependencies (`tasks.depends_on_task_id`), preserves completed tasks, rest days, goal deadlines, and daily limits across goals, schedules whole tasks within a bounded horizon, and lists unplaceable tasks in `unscheduled` with reasons.
- API: `POST /coach/action`, `GET/POST /check-ins`, `GET /schedule`, `GET /schedule/history`, `POST /schedule/propose`, `POST /schedule/{id}/approve`, `POST /schedule/{id}/reject`. Approval verifies owner, pending status, expiry, snapshot freshness, revalidates constraints, applies atomically via `apply_schedule_proposal`, logs history, and is idempotent on repeat calls.

## Day 3 checks

- Run `python -m pytest backend` (51 tests: 12 Day 1 + 27 Day 2 + 12 Day 3) and `npm run build` in `frontend`.
- In Hindi on `/coach`, create one task, confirm, complete it by voice, and refresh to verify persistence. Reject one proposed write (no DB change). Test an ambiguous task name and verify clarification is requested.
- Say “I missed three days; I have one hour tomorrow.” Inspect before/after dates, reasons, and per-day capacity. Reject once, regenerate, approve, and verify changed dates persist.
- Verify the manual Recovery check-in panel on `/planner` works when `SARVAM_API_KEY` is unset. Record results in [BUILD_STATUS.md](BUILD_STATUS.md).

## Day 4 insights, focus & UI polish

- **Theme system:** Light, Dark, and System preferences persisted in `localStorage` with zero initial flash (`frontend/src/theme.jsx` + inline `<head>` script).
- **Insights (`/insights`, `GET /insights`):** deterministic daily counts/minutes, completion rate (`No data` when 0 scheduled), streak, overdue rates by goal/priority/weekday with denominators, recurring missed tasks, reported check-in reasons, and recent schedule changes. Pattern suggestions require at least **5 due tasks over 3 distinct days**; zero LLM calls.
- **Focus Mode (`/focus`, `/focus/*`):** task-linked configurable 25m focus / 5m break timer with persisted timestamps, pause-excluded active elapsed seconds, refresh restore, idempotent end, and no automatic task completion.
- **Planner polish:** Daily and Weekly views, inline capacity bars, status filter (`All` / `Pending` / `Overdue` / `Done`), and properly wrapped weekly task cards.

## Accountability Buddy

- **Single-page dashboard (`/buddy` & `/buddy/invite/:token`):** invite one trusted friend via a cryptographically random, single-use, 48-hour expiring link (only SHA-256 hash stored in `accountability_buddies`).
- **Owner privacy controls:** individual toggle switches (`share_today_tasks`, `share_completion_status`, `share_streak`, all disabled by default). Changing a permission updates the buddy's view immediately.
- **Read-only buddy dashboard:** dynamically renders only permission-enabled sections via `get_buddy_dashboard` RPC. No tabs, no empty placeholders for disabled permissions.
- **Missed-day nudges & voice encouragement:** two-consecutive-missed-days detector (`POST /buddy/nudges/evaluate`, deduplicated per `owner_id + trigger_date`) and short private voice encouragement notes (`POST /buddy/messages`, `GET /buddy/messages/{id}/audio`, Play/Pause/Resume/Replay, no autoplay, zero Sarvam calls).
- **Immediate revocation:** revoking removes access across both backend endpoints and Supabase RLS policies (`202612280004_buddy_revoke_rls.sql`), clears stale UI state immediately, invalidates old invite tokens, and keeps all goals/tasks intact.

## Verification

- `python -m pytest backend -q` (70 tests: Day 1–4 + Accountability Buddy)
- `node --test frontend/src/weeklyChart.test.js` (1 test)
- `npm run build --prefix frontend` (Vite production build)

## Deployment

Use Render with the repository root, build command `pip install -r backend/requirements.txt` and start command `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`. Configure `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SARVAM_API_KEY`, `SARVAM_MODEL` and `FRONTEND_ORIGIN` there (optionally `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `SARVAM_TTS_SPEAKER`). Browser microphone access needs the HTTPS site. Link Vercel to the `frontend` directory using Vite and set `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY` and `VITE_API_URL` to the corresponding public values. Add the Vercel HTTPS origin in Supabase Auth. Verify the deployed login, API requests, and release checks before tagging.

The Supabase publishable key is intended for the browser. Keep the Sarvam key server-side and out of Git. Keep `.env.example` blank; real values belong in the ignored `.env`.
