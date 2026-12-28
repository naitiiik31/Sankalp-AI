begin;

-- Enforce active accepted buddy relationship in RLS for voice messages and nudges.
drop policy if exists participants_read_nudges on public.buddy_nudges;
create policy participants_read_nudges on public.buddy_nudges
  for select to authenticated
  using (
    exists (
      select 1 from public.accountability_buddies b
      where b.owner_id = buddy_nudges.owner_id
        and b.buddy_user_id = buddy_nudges.buddy_user_id
        and b.invitation_status = 'accepted'
        and (b.owner_id = (select auth.uid()) or b.buddy_user_id = (select auth.uid()))
    )
  );

drop policy if exists buddy_update_nudges on public.buddy_nudges;
create policy buddy_update_nudges on public.buddy_nudges
  for update to authenticated
  using (
    (select auth.uid()) = buddy_user_id
    and exists (
      select 1 from public.accountability_buddies b
      where b.owner_id = buddy_nudges.owner_id
        and b.buddy_user_id = (select auth.uid())
        and b.invitation_status = 'accepted'
    )
  )
  with check ((select auth.uid()) = buddy_user_id);

drop policy if exists participants_read_voice_messages on public.buddy_voice_messages;
create policy participants_read_voice_messages on public.buddy_voice_messages
  for select to authenticated
  using (
    exists (
      select 1 from public.accountability_buddies b
      where b.owner_id = buddy_voice_messages.recipient_id
        and b.buddy_user_id = buddy_voice_messages.sender_id
        and b.invitation_status = 'accepted'
        and (b.owner_id = (select auth.uid()) or b.buddy_user_id = (select auth.uid()))
    )
  );

drop policy if exists recipient_update_voice_messages on public.buddy_voice_messages;
create policy recipient_update_voice_messages on public.buddy_voice_messages
  for update to authenticated
  using (
    (select auth.uid()) = recipient_id
    and exists (
      select 1 from public.accountability_buddies b
      where b.owner_id = (select auth.uid())
        and b.buddy_user_id = buddy_voice_messages.sender_id
        and b.invitation_status = 'accepted'
    )
  )
  with check ((select auth.uid()) = recipient_id);

commit;
