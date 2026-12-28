begin;

-- Enable pgcrypto for SHA-256 token hashing inside security definer RPCs.
create extension if not exists pgcrypto;

-- 1. Accountability buddy relationships & single-use hashed invitations.
create table if not exists public.accountability_buddies (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  buddy_user_id uuid references auth.users on delete set null,
  invitation_token_hash text unique,
  invitation_status text not null default 'pending'
    check (invitation_status in ('pending', 'accepted', 'revoked')),
  expires_at timestamptz not null,
  accepted_at timestamptz,
  revoked_at timestamptz,
  created_at timestamptz not null default now()
);

-- Enforce at most one active or pending buddy per owner.
create unique index if not exists accountability_buddies_one_active_owner_idx
  on public.accountability_buddies (owner_id)
  where invitation_status in ('pending', 'accepted');

create index if not exists accountability_buddies_buddy_idx
  on public.accountability_buddies (buddy_user_id, invitation_status);

alter table public.accountability_buddies enable row level security;
revoke all on public.accountability_buddies from anon, authenticated;
grant select, insert, update, delete on public.accountability_buddies to authenticated;

drop policy if exists owner_manage_buddies on public.accountability_buddies;
create policy owner_manage_buddies on public.accountability_buddies
  to authenticated
  using ((select auth.uid()) = owner_id)
  with check ((select auth.uid()) = owner_id);

drop policy if exists buddy_read_accepted on public.accountability_buddies;
create policy buddy_read_accepted on public.accountability_buddies
  for select to authenticated
  using ((select auth.uid()) = buddy_user_id and invitation_status = 'accepted');

-- 2. Owner privacy / sharing settings (all disabled by default).
create table if not exists public.buddy_share_settings (
  owner_id uuid primary key references auth.users on delete cascade default auth.uid(),
  share_today_tasks boolean not null default false,
  share_completion_status boolean not null default false,
  share_streak boolean not null default false,
  updated_at timestamptz not null default now()
);

alter table public.buddy_share_settings enable row level security;
revoke all on public.buddy_share_settings from anon, authenticated;
grant select, insert, update, delete on public.buddy_share_settings to authenticated;

drop policy if exists owner_manage_share_settings on public.buddy_share_settings;
create policy owner_manage_share_settings on public.buddy_share_settings
  to authenticated
  using ((select auth.uid()) = owner_id)
  with check ((select auth.uid()) = owner_id);

-- 3. Missed-day accountability nudges (deduplicated per owner_id + trigger_date).
create table if not exists public.buddy_nudges (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade,
  buddy_user_id uuid not null references auth.users on delete cascade,
  trigger_date date not null,
  status text not null default 'pending' check (status in ('pending', 'sent', 'dismissed')),
  created_at timestamptz not null default now(),
  unique (owner_id, trigger_date)
);

create index if not exists buddy_nudges_buddy_idx
  on public.buddy_nudges (buddy_user_id, created_at desc);

alter table public.buddy_nudges enable row level security;
revoke all on public.buddy_nudges from anon, authenticated;
grant select, insert, update on public.buddy_nudges to authenticated;

drop policy if exists participants_read_nudges on public.buddy_nudges;
create policy participants_read_nudges on public.buddy_nudges
  for select to authenticated
  using ((select auth.uid()) = owner_id or (select auth.uid()) = buddy_user_id);

drop policy if exists participants_insert_nudges on public.buddy_nudges;
create policy participants_insert_nudges on public.buddy_nudges
  for insert to authenticated
  with check (
    (select auth.uid()) = owner_id
    or (
      (select auth.uid()) = buddy_user_id
      and exists (
        select 1 from public.accountability_buddies b
        where b.owner_id = buddy_nudges.owner_id
          and b.buddy_user_id = (select auth.uid())
          and b.invitation_status = 'accepted'
      )
    )
  );

drop policy if exists buddy_update_nudges on public.buddy_nudges;
create policy buddy_update_nudges on public.buddy_nudges
  for update to authenticated
  using ((select auth.uid()) = buddy_user_id)
  with check ((select auth.uid()) = buddy_user_id);

-- 4. Access-controlled short voice encouragement messages (never public).
create table if not exists public.buddy_voice_messages (
  id uuid primary key default gen_random_uuid(),
  nudge_id uuid references public.buddy_nudges(id) on delete set null,
  sender_id uuid not null references auth.users on delete cascade default auth.uid(),
  recipient_id uuid not null references auth.users on delete cascade,
  audio_mime text not null check (
    audio_mime in ('audio/webm', 'audio/ogg', 'audio/mp4', 'audio/mpeg', 'audio/wav', 'audio/x-wav', 'audio/aac')
  ),
  audio_data text not null check (length(audio_data) between 1 and 700000),
  duration_seconds integer not null default 0 check (duration_seconds between 0 and 30),
  delivery_status text not null default 'sent' check (delivery_status in ('sent', 'played')),
  created_at timestamptz not null default now()
);

create index if not exists buddy_voice_recipient_idx
  on public.buddy_voice_messages (recipient_id, created_at desc);

create index if not exists buddy_voice_sender_idx
  on public.buddy_voice_messages (sender_id, created_at desc);

alter table public.buddy_voice_messages enable row level security;
revoke all on public.buddy_voice_messages from anon, authenticated;
grant select, insert, update on public.buddy_voice_messages to authenticated;

drop policy if exists participants_read_voice_messages on public.buddy_voice_messages;
create policy participants_read_voice_messages on public.buddy_voice_messages
  for select to authenticated
  using ((select auth.uid()) = sender_id or (select auth.uid()) = recipient_id);

drop policy if exists buddy_insert_voice_messages on public.buddy_voice_messages;
create policy buddy_insert_voice_messages on public.buddy_voice_messages
  for insert to authenticated
  with check (
    (select auth.uid()) = sender_id
    and exists (
      select 1 from public.accountability_buddies b
      where b.owner_id = buddy_voice_messages.recipient_id
        and b.buddy_user_id = (select auth.uid())
        and b.invitation_status = 'accepted'
    )
  );

drop policy if exists recipient_update_voice_messages on public.buddy_voice_messages;
create policy recipient_update_voice_messages on public.buddy_voice_messages
  for update to authenticated
  using ((select auth.uid()) = recipient_id)
  with check ((select auth.uid()) = recipient_id);

-- 5. Security definer RPC: atomically accept a single-use hashed invitation token.
create or replace function public.accept_buddy_invitation(raw_token text)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  caller uuid := auth.uid();
  token_hash text;
  invite public.accountability_buddies%rowtype;
begin
  if caller is null then raise insufficient_privilege; end if;
  if raw_token is null or length(trim(raw_token)) < 16 then
    raise sqlstate 'PT404' using message = 'Invalid invitation token.';
  end if;

  token_hash := encode(extensions.digest(trim(raw_token), 'sha256'), 'hex');

  select * into invite from public.accountability_buddies
    where invitation_token_hash = token_hash for update;
  if not found then
    raise sqlstate 'PT404' using message = 'This invitation link is invalid or has already been used.';
  end if;
  if invite.invitation_status <> 'pending' then
    raise sqlstate 'PT409' using message = 'This invitation is no longer pending.';
  end if;
  if invite.expires_at <= now() then
    update public.accountability_buddies
      set invitation_status = 'revoked', invitation_token_hash = null, revoked_at = now()
      where id = invite.id;
    raise sqlstate 'PT409' using message = 'This invitation link has expired.';
  end if;
  if invite.owner_id = caller then
    raise sqlstate 'PT409' using message = 'You cannot accept your own accountability invitation.';
  end if;

  update public.accountability_buddies
    set buddy_user_id = caller,
        invitation_status = 'accepted',
        invitation_token_hash = null,
        accepted_at = now()
    where id = invite.id;

  return jsonb_build_object(
    'id', invite.id,
    'owner_id', invite.owner_id,
    'invitation_status', 'accepted',
    'accepted_at', now()
  );
end $$;

revoke all on function public.accept_buddy_invitation(text) from public, anon, authenticated;
grant execute on function public.accept_buddy_invitation(text) to authenticated;

-- 6. Security definer RPC: strict read-only buddy dashboard exposing ONLY approved fields.
create or replace function public.get_buddy_dashboard(target_owner uuid)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  caller uuid := auth.uid();
  link public.accountability_buddies%rowtype;
  profile public.profiles%rowtype;
  settings public.buddy_share_settings%rowtype;
  owner_today date;
  tasks_json jsonb := '[]'::jsonb;
  completed_count integer := null;
  total_count integer := null;
  streak_count integer := null;
  cursor_date date;
  has_done boolean;
  s_today boolean := false;
  s_status boolean := false;
  s_streak boolean := false;
  updated_ts timestamptz := now();
begin
  if caller is null then raise insufficient_privilege; end if;

  select * into link from public.accountability_buddies
    where owner_id = target_owner
      and buddy_user_id = caller
      and invitation_status = 'accepted';
  if not found then
    raise sqlstate 'PT403' using message = 'You do not have access to this accountability dashboard.';
  end if;

  select * into profile from public.profiles where owner = target_owner;
  if not found then
    return jsonb_build_object(
      'owner_id', target_owner,
      'owner_name', 'Sankalp user',
      'share_today_tasks', false,
      'share_completion_status', false,
      'share_streak', false,
      'today_tasks', '[]'::jsonb,
      'completion_summary', null,
      'streak_days', null,
      'last_updated_at', now()
    );
  end if;

  select * into settings from public.buddy_share_settings where owner_id = target_owner;
  if found then
    s_today := settings.share_today_tasks;
    s_status := settings.share_completion_status;
    s_streak := settings.share_streak;
    updated_ts := settings.updated_at;
  end if;

  owner_today := (now() at time zone coalesce(nullif(profile.timezone, ''), 'UTC'))::date;

  if s_today then
    select coalesce(jsonb_agg(
      case
        when s_status then jsonb_build_object(
          'title', t.title,
          'estimated_minutes', t.estimated_minutes,
          'priority', t.priority,
          'status', t.status
        )
        else jsonb_build_object(
          'title', t.title,
          'estimated_minutes', t.estimated_minutes,
          'priority', t.priority
        )
      end
      order by t.priority, t.title
    ), '[]'::jsonb)
    into tasks_json
    from public.tasks t
    where t.owner = target_owner and t.scheduled_date = owner_today;
  end if;

  if s_status then
    select count(*), count(*) filter (where status = 'completed')
      into total_count, completed_count
      from public.tasks
      where owner = target_owner and scheduled_date = owner_today;
  end if;

  if s_streak then
    select exists (
      select 1 from public.tasks
      where owner = target_owner and scheduled_date = owner_today and status = 'completed'
    ) into has_done;
    cursor_date := case when has_done then owner_today else owner_today - 1 end;
    streak_count := 0;
    loop
      select exists (
        select 1 from public.tasks
        where owner = target_owner and scheduled_date = cursor_date and status = 'completed'
      ) into has_done;
      exit when not has_done;
      streak_count := streak_count + 1;
      cursor_date := cursor_date - 1;
    end loop;
  end if;

  return jsonb_build_object(
    'owner_id', target_owner,
    'owner_name', profile.name,
    'share_today_tasks', s_today,
    'share_completion_status', s_status,
    'share_streak', s_streak,
    'today_tasks', tasks_json,
    'completion_summary', case when s_status then
      jsonb_build_object('completed', completed_count, 'total', total_count)
      else null end,
    'streak_days', streak_count,
    'last_updated_at', updated_ts
  );
end $$;

revoke all on function public.get_buddy_dashboard(uuid) from public, anon, authenticated;
grant execute on function public.get_buddy_dashboard(uuid) to authenticated;

commit;
