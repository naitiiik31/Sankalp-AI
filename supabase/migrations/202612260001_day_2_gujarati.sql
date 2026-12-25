-- Day 2: allow Gujarati as a profile language. Additive: widens the check, keeps all rows.
begin;

alter table public.profiles drop constraint if exists profiles_language_check;
alter table public.profiles add constraint profiles_language_check
  check (language in ('Hinglish', 'Hindi', 'English', 'Gujarati'));

commit;
