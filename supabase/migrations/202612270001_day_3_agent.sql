begin;

-- Optional task dependency for deterministic recovery ordering (additive, nullable).
alter table public.tasks
  add column if not exists depends_on_task_id uuid references public.tasks(id) on delete set null;

create index if not exists tasks_depends_on_idx on public.tasks (owner, depends_on_task_id)
  where depends_on_task_id is not null;

-- Dated accountability check-ins.
create table public.check_ins (
  id uuid primary key default gen_random_uuid(),
  owner uuid not null references auth.users on delete cascade default auth.uid(),
  check_in_date date not null,
  missed_task_ids uuid[] not null default '{}',
  reason text not null default '' check (length(reason) <= 500),
  tomorrow_minutes integer check (tomorrow_minutes is null or tomorrow_minutes between 0 and 720),
  created_at timestamptz not null default now()
);

create index check_ins_owner_date_idx on public.check_ins (owner, check_in_date desc);

-- Stored, versioned, expiring schedule recovery proposals.
create table public.schedule_proposals (
  id uuid primary key default gen_random_uuid(),
  owner uuid not null references auth.users on delete cascade default auth.uid(),
  status text not null default 'pending' check (status in ('pending', 'approved', 'rejected', 'expired')),
  version integer not null default 1 check (version >= 1),
  expires_at timestamptz not null,
  reason text not null default '' check (length(reason) <= 500),
  check_in_id uuid references public.check_ins(id) on delete set null,
  tomorrow_minutes integer check (tomorrow_minutes is null or tomorrow_minutes between 0 and 720),
  changes jsonb not null default '[]'::jsonb,
  unscheduled jsonb not null default '[]'::jsonb,
  day_capacity jsonb not null default '[]'::jsonb,
  snapshot_hash text not null,
  created_at timestamptz not null default now(),
  decided_at timestamptz
);

create index schedule_proposals_owner_idx on public.schedule_proposals (owner, created_at desc);

-- History of applied schedule changes.
create table public.schedule_history (
  id uuid primary key default gen_random_uuid(),
  owner uuid not null references auth.users on delete cascade default auth.uid(),
  proposal_id uuid not null references public.schedule_proposals(id) on delete cascade,
  task_id uuid references public.tasks(id) on delete set null,
  task_title text not null check (length(trim(task_title)) between 1 and 120),
  from_date date not null,
  to_date date not null,
  reason text not null default '' check (length(reason) <= 500),
  applied_at timestamptz not null default now()
);

create index schedule_history_owner_idx on public.schedule_history (owner, applied_at desc);

do $$
declare table_name text;
begin
  foreach table_name in array array['check_ins', 'schedule_proposals', 'schedule_history'] loop
    execute format('alter table public.%I enable row level security', table_name);
    execute format('revoke all on public.%I from anon, authenticated', table_name);
    execute format('grant select, insert, update, delete on public.%I to authenticated', table_name);
    execute format('create policy own_records on public.%I to authenticated using ((select auth.uid()) = owner) with check ((select auth.uid()) = owner)', table_name);
  end loop;
end $$;

-- Atomically validate, apply and log a pending schedule proposal (idempotent on already-approved).
create function public.apply_schedule_proposal(
  target_proposal_id uuid,
  expected_snapshot_hash text,
  tomorrow_date date default null
)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare
  caller uuid := auth.uid();
  proposal public.schedule_proposals%rowtype;
  profile public.profiles%rowtype;
  item jsonb;
  task_row public.tasks%rowtype;
  goal_row public.goals%rowtype;
  dep_row public.tasks%rowtype;
  from_dt date;
  to_dt date;
  day_limit integer;
  day_booked integer;
  dep_target date;
  applied_count integer := 0;
begin
  if caller is null then raise insufficient_privilege; end if;
  perform pg_advisory_xact_lock(hashtextextended(caller::text, 0));

  select * into proposal from public.schedule_proposals
    where id = target_proposal_id and owner = caller for update;
  if not found then
    raise sqlstate 'PT404' using message = 'Proposal not found.';
  end if;

  if proposal.status = 'approved' then
    return jsonb_build_object(
      'id', proposal.id,
      'status', 'approved',
      'already_applied', true,
      'applied_count', jsonb_array_length(proposal.changes)
    );
  end if;

  if proposal.status <> 'pending' then
    raise sqlstate 'PT409' using message = 'This proposal is no longer pending.';
  end if;

  if proposal.expires_at <= now() then
    update public.schedule_proposals set status = 'expired', decided_at = now() where id = proposal.id;
    raise sqlstate 'PT409' using message = 'This proposal has expired. Generate a fresh recovery plan.';
  end if;

  if expected_snapshot_hash is null or proposal.snapshot_hash <> expected_snapshot_hash then
    raise sqlstate 'PT409' using message = 'Your tasks or availability changed. Generate a fresh recovery plan.';
  end if;

  select * into profile from public.profiles where owner = caller for update;
  if not found then
    raise sqlstate 'PT409' using message = 'Complete onboarding before applying a schedule.';
  end if;

  -- First pass: validate each changed task and its target date.
  for item in select * from jsonb_array_elements(proposal.changes) loop
    from_dt := (item->>'from_date')::date;
    to_dt := (item->>'to_date')::date;

    select * into task_row from public.tasks
      where id = (item->>'task_id')::uuid and owner = caller for update;
    if not found then
      raise sqlstate 'PT409' using message = 'A task in this proposal no longer exists. Regenerate.';
    end if;
    if task_row.status <> 'pending' then
      raise sqlstate 'PT409' using message = 'A task in this proposal is already completed. Regenerate.';
    end if;
    if task_row.scheduled_date <> from_dt then
      raise sqlstate 'PT409' using message = 'A task date changed since this proposal was created. Regenerate.';
    end if;
    if (extract(isodow from to_dt)::integer - 1) = any(profile.rest_days) then
      raise sqlstate 'PT409' using message = 'Target date falls on a rest day. Regenerate.';
    end if;

    select * into goal_row from public.goals where id = task_row.goal_id and owner = caller;
    if not found or to_dt > goal_row.due_date then
      raise sqlstate 'PT409' using message = 'A proposed date exceeds its goal deadline. Regenerate.';
    end if;
  end loop;

  -- Apply task date updates.
  for item in select * from jsonb_array_elements(proposal.changes) loop
    to_dt := (item->>'to_date')::date;
    update public.tasks
      set scheduled_date = to_dt
      where id = (item->>'task_id')::uuid and owner = caller;
    applied_count := applied_count + 1;
  end loop;

  -- Revalidate daily capacity and dependency ordering against the updated state.
  for item in select * from jsonb_array_elements(proposal.changes) loop
    to_dt := (item->>'to_date')::date;
    day_limit := profile.daily_minutes;
    if tomorrow_date is not null and to_dt = tomorrow_date and proposal.tomorrow_minutes is not null then
      day_limit := proposal.tomorrow_minutes;
    end if;

    select coalesce(sum(t.estimated_minutes), 0) into day_booked
      from public.tasks t
      where t.owner = caller and t.scheduled_date = to_dt;
    if day_booked > day_limit then
      raise sqlstate 'PT409' using message = 'A target day would exceed your daily minutes limit. Regenerate.';
    end if;

    select * into task_row from public.tasks
      where id = (item->>'task_id')::uuid and owner = caller;
    if task_row.depends_on_task_id is not null then
      select * into dep_row from public.tasks
        where id = task_row.depends_on_task_id and owner = caller;
      if found and dep_row.status = 'pending' then
        dep_target := dep_row.scheduled_date;
        if dep_target > to_dt then
          raise sqlstate 'PT409' using message = 'A task cannot be scheduled before its prerequisite. Regenerate.';
        end if;
      end if;
    end if;
  end loop;

  -- Record history.
  insert into public.schedule_history (owner, proposal_id, task_id, task_title, from_date, to_date, reason)
  select
    caller,
    proposal.id,
    (c->>'task_id')::uuid,
    c->>'title',
    (c->>'from_date')::date,
    (c->>'to_date')::date,
    coalesce(c->>'reason', '')
  from jsonb_array_elements(proposal.changes) as c;

  update public.schedule_proposals
    set status = 'approved', decided_at = now()
    where id = proposal.id;

  return jsonb_build_object(
    'id', proposal.id,
    'status', 'approved',
    'already_applied', false,
    'applied_count', applied_count
  );
end $$;

revoke all on function public.apply_schedule_proposal(uuid, text, date) from public, anon, authenticated;
grant execute on function public.apply_schedule_proposal(uuid, text, date) to authenticated;

commit;
