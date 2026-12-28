begin;

-- Remove global pause accountability setting; individual permissions alone govern visibility.
alter table public.buddy_share_settings drop column if exists paused;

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
