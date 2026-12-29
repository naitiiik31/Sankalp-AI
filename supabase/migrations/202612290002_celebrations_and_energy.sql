begin;

-- Day 5 v0.5: Idempotent user milestones & daily energy check-ins (strict RLS).
create table if not exists public.user_achievements (
  id uuid primary key default gen_random_uuid(),
  owner uuid not null references auth.users on delete cascade default auth.uid(),
  milestone_key text not null check (length(trim(milestone_key)) between 1 and 120),
  title text not null check (length(trim(title)) between 1 and 120),
  category text not null check (category in ('task', 'daily', 'streak', 'goal')),
  achieved_date date not null,
  created_at timestamptz not null default now(),
  unique (owner, milestone_key)
);

create index if not exists user_achievements_owner_date_idx
  on public.user_achievements (owner, achieved_date desc);

alter table public.user_achievements enable row level security;
revoke all on public.user_achievements from anon, authenticated;
grant select, insert, delete on public.user_achievements to authenticated;

drop policy if exists own_records on public.user_achievements;
create policy own_records on public.user_achievements
  to authenticated
  using ((select auth.uid()) = owner)
  with check ((select auth.uid()) = owner);

create table if not exists public.energy_check_ins (
  id uuid primary key default gen_random_uuid(),
  owner uuid not null references auth.users on delete cascade default auth.uid(),
  check_in_date date not null,
  energy_level text not null check (energy_level in ('low', 'medium', 'high')),
  available_minutes integer not null check (available_minutes between 0 and 720),
  updated_at timestamptz not null default now(),
  unique (owner, check_in_date)
);

create index if not exists energy_check_ins_owner_date_idx
  on public.energy_check_ins (owner, check_in_date desc);

alter table public.energy_check_ins enable row level security;
revoke all on public.energy_check_ins from anon, authenticated;
grant select, insert, update, delete on public.energy_check_ins to authenticated;

drop policy if exists own_records on public.energy_check_ins;
create policy own_records on public.energy_check_ins
  to authenticated
  using ((select auth.uid()) = owner)
  with check ((select auth.uid()) = owner);

commit;
