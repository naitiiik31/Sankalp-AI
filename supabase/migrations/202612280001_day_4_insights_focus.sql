begin;

-- Day 4: Additive, user-owned focus_sessions table with RLS.
-- Never claims automatic task completion; tracks actual timestamps and active elapsed seconds.
create table if not exists public.focus_sessions (
  id uuid primary key default gen_random_uuid(),
  owner uuid not null references auth.users on delete cascade default auth.uid(),
  task_id uuid references public.tasks(id) on delete set null,
  task_title text not null default '' check (length(task_title) <= 120),
  mode text not null default 'focus' check (mode in ('focus', 'break')),
  status text not null default 'running' check (status in ('running', 'paused', 'completed', 'ended')),
  target_seconds integer not null check (target_seconds between 60 and 10800),
  elapsed_active_seconds integer not null default 0 check (elapsed_active_seconds >= 0 and elapsed_active_seconds <= 86400),
  started_at timestamptz not null default now(),
  last_resumed_at timestamptz,
  paused_at timestamptz,
  ended_at timestamptz,
  created_at timestamptz not null default now()
);

create index if not exists focus_sessions_owner_idx on public.focus_sessions (owner, started_at desc);
create index if not exists focus_sessions_owner_active_idx on public.focus_sessions (owner, status)
  where status in ('running', 'paused');

alter table public.focus_sessions enable row level security;
revoke all on public.focus_sessions from anon, authenticated;
grant select, insert, update, delete on public.focus_sessions to authenticated;

drop policy if exists own_records on public.focus_sessions;
create policy own_records on public.focus_sessions
  to authenticated
  using ((select auth.uid()) = owner)
  with check ((select auth.uid()) = owner);

commit;
