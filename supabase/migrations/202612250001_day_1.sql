begin;

create table public.profiles (
  owner uuid primary key references auth.users on delete cascade default auth.uid(),
  name text not null check (length(trim(name)) between 1 and 80),
  language text not null check (language in ('Hinglish', 'Hindi', 'English')),
  timezone text not null,
  daily_minutes integer not null check (daily_minutes between 1 and 720),
  rest_days integer[] not null default '{6}' check (
    rest_days <@ array[0,1,2,3,4,5,6] and array_position(rest_days, null) is null
  )
);

create table public.goals (
  id uuid primary key default gen_random_uuid(),
  owner uuid not null references auth.users on delete cascade default auth.uid(),
  title text not null check (length(trim(title)) between 1 and 120),
  description text not null default '' check (length(description) <= 1000),
  start_date date not null,
  due_date date not null check (due_date >= start_date),
  status text not null default 'active' check (status in ('active', 'completed')),
  priority text not null default 'medium' check (priority in ('low', 'medium', 'high')),
  daily_minutes integer not null check (daily_minutes between 1 and 720),
  estimated_minutes integer generated always as (daily_minutes) stored,
  unique (owner, id)
);

create table public.milestones (
  id uuid primary key default gen_random_uuid(),
  owner uuid not null default auth.uid(),
  goal_id uuid not null,
  title text not null check (length(trim(title)) between 1 and 120),
  due_date date not null,
  status text not null default 'pending' check (status in ('pending', 'completed')),
  priority text not null default 'medium' check (priority in ('low', 'medium', 'high')),
  estimated_minutes integer not null default 0 check (estimated_minutes between 0 and 5040),
  foreign key (owner, goal_id) references public.goals (owner, id) on delete cascade
);

create table public.tasks (
  id uuid primary key default gen_random_uuid(),
  owner uuid not null default auth.uid(),
  goal_id uuid not null,
  title text not null check (length(trim(title)) between 1 and 120),
  scheduled_date date not null,
  status text not null default 'pending' check (status in ('pending', 'completed')),
  priority text not null default 'medium' check (priority in ('low', 'medium', 'high')),
  estimated_minutes integer not null check (estimated_minutes between 1 and 720),
  foreign key (owner, goal_id) references public.goals (owner, id) on delete cascade
);

create index milestones_goal_idx on public.milestones (owner, goal_id);
create index tasks_goal_idx on public.tasks (owner, goal_id);
create index tasks_date_idx on public.tasks (owner, scheduled_date);

do $$
declare table_name text;
begin
  foreach table_name in array array['profiles', 'goals', 'milestones', 'tasks'] loop
    execute format('alter table public.%I enable row level security', table_name);
    execute format('revoke all on public.%I from anon, authenticated', table_name);
    execute format('grant select, insert, update, delete on public.%I to authenticated', table_name);
    execute format('create policy own_records on public.%I to authenticated using ((select auth.uid()) = owner) with check ((select auth.uid()) = owner)', table_name);
  end loop;
end $$;

create schema if not exists private;
create table private.generation_quota (
  day date not null,
  scope text not null,
  calls integer not null default 0,
  primary key (day, scope)
);

create function public.claim_generation() returns boolean
language plpgsql security definer set search_path = '' as $$
declare
  caller text := auth.uid()::text;
  today date := (now() at time zone 'UTC')::date;
  global_calls integer;
  user_calls integer;
begin
  if caller is null then return false; end if;
  insert into private.generation_quota(day, scope) values (today, 'global')
    on conflict do nothing;
  select calls into global_calls from private.generation_quota
    where day = today and scope = 'global' for update;
  if global_calls >= 15 then return false; end if;
  insert into private.generation_quota(day, scope) values (today, caller)
    on conflict do nothing;
  select calls into user_calls from private.generation_quota
    where day = today and scope = caller;
  if user_calls >= 3 then return false; end if;
  update private.generation_quota set calls = calls + 1
    where day = today and scope in ('global', caller);
  return true;
end $$;

revoke all on function public.claim_generation() from public, anon, authenticated;
grant execute on function public.claim_generation() to authenticated;

create function private.lock_task_owner() returns trigger
language plpgsql set search_path = '' as $$
begin
  perform pg_advisory_xact_lock(hashtextextended(coalesce(new.owner, old.owner)::text, 0));
  return coalesce(new, old);
end $$;

create trigger serialize_task_writes before insert or update or delete on public.tasks
for each row execute function private.lock_task_owner();

create function public.save_initial_plan(goal_data jsonb, milestone_data jsonb, task_data jsonb)
returns uuid language plpgsql security invoker set search_path = '' as $$
declare
  caller uuid := auth.uid();
  goal_id uuid := (goal_data->>'id')::uuid;
  starts date := (goal_data->>'start_date')::date;
  ends date := (goal_data->>'due_date')::date;
  goal_budget integer := (goal_data->>'daily_minutes')::integer;
  profile public.profiles%rowtype;
begin
  if caller is null then raise insufficient_privilege; end if;
  perform pg_advisory_xact_lock(hashtextextended(caller::text, 0));
  if exists (select 1 from public.goals where id = goal_id) then return goal_id; end if;
  select * into profile from public.profiles where owner = caller for update;
  if not found then raise sqlstate 'PT409' using message = 'Complete onboarding before saving a plan.'; end if;
  if jsonb_array_length(milestone_data) not between 1 and 4 or jsonb_array_length(task_data) not between 1 and 14
    or exists (
      select 1 from jsonb_to_recordset(milestone_data) as m(due_date date)
      where m.due_date not between starts and ends
    )
    or exists (
      select 1
      from jsonb_to_recordset(task_data) as t(scheduled_date date, estimated_minutes integer)
      group by t.scheduled_date
      having t.scheduled_date not between starts and least(ends, starts + 6)
        or (extract(isodow from t.scheduled_date)::integer - 1) = any(profile.rest_days)
        or count(*) > 2 or sum(t.estimated_minutes) > goal_budget
        or sum(t.estimated_minutes) + coalesce((
          select sum(existing.estimated_minutes) from public.tasks existing
          where existing.owner = caller and existing.scheduled_date = t.scheduled_date
        ), 0) > profile.daily_minutes
    ) then
    raise sqlstate 'PT409' using message = 'Plan conflicts with current availability. Generate a new preview.';
  end if;

  insert into public.goals (id, owner, title, description, start_date, due_date, priority, daily_minutes)
    values (goal_id, caller, goal_data->>'title', goal_data->>'description', starts, ends, goal_data->>'priority', goal_budget);
  insert into public.milestones (owner, goal_id, title, due_date, priority, estimated_minutes)
    select caller, goal_id, m.title, m.due_date, goal_data->>'priority', m.estimated_minutes
    from jsonb_to_recordset(milestone_data) as m(title text, due_date date, estimated_minutes integer);
  insert into public.tasks (owner, goal_id, title, scheduled_date, priority, estimated_minutes)
    select caller, goal_id, t.title, t.scheduled_date, t.priority, t.estimated_minutes
    from jsonb_to_recordset(task_data) as t(title text, scheduled_date date, priority text, estimated_minutes integer);
  return goal_id;
end $$;

revoke all on function public.save_initial_plan(jsonb, jsonb, jsonb) from public, anon, authenticated;
grant execute on function public.save_initial_plan(jsonb, jsonb, jsonb) to authenticated;

commit;
