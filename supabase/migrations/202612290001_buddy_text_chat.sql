begin;

-- Day 5 v0.5: Accountability Buddy two-way text chat with strict active-link RLS.
create table if not exists public.buddy_text_messages (
  id uuid primary key default gen_random_uuid(),
  sender_id uuid not null references auth.users on delete cascade default auth.uid(),
  recipient_id uuid not null references auth.users on delete cascade,
  message_text text not null check (length(trim(message_text)) between 1 and 1000),
  created_at timestamptz not null default now(),
  check (sender_id <> recipient_id)
);

create index if not exists buddy_text_pair_time_idx
  on public.buddy_text_messages (sender_id, recipient_id, created_at);

create index if not exists buddy_text_recipient_time_idx
  on public.buddy_text_messages (recipient_id, sender_id, created_at);

alter table public.buddy_text_messages enable row level security;
revoke all on public.buddy_text_messages from anon, authenticated;
grant select, insert on public.buddy_text_messages to authenticated;

drop policy if exists participants_read_text_messages on public.buddy_text_messages;
create policy participants_read_text_messages on public.buddy_text_messages
  for select to authenticated
  using (
    (select auth.uid()) in (sender_id, recipient_id)
    and exists (
      select 1 from public.accountability_buddies b
      where b.invitation_status = 'accepted'
        and (
          (b.owner_id = buddy_text_messages.sender_id and b.buddy_user_id = buddy_text_messages.recipient_id)
          or (b.owner_id = buddy_text_messages.recipient_id and b.buddy_user_id = buddy_text_messages.sender_id)
        )
    )
  );

drop policy if exists participants_insert_text_messages on public.buddy_text_messages;
create policy participants_insert_text_messages on public.buddy_text_messages
  for insert to authenticated
  with check (
    (select auth.uid()) = sender_id
    and sender_id <> recipient_id
    and exists (
      select 1 from public.accountability_buddies b
      where b.invitation_status = 'accepted'
        and (
          (b.owner_id = buddy_text_messages.sender_id and b.buddy_user_id = buddy_text_messages.recipient_id)
          or (b.owner_id = buddy_text_messages.recipient_id and b.buddy_user_id = buddy_text_messages.sender_id)
        )
    )
  );

commit;
