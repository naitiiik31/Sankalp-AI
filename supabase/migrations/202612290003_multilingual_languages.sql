begin;

-- Additive migration: expand profiles.language check to the 12 configured Sankalp AI coaching languages.
alter table public.profiles
  drop constraint if exists profiles_language_check;

alter table public.profiles
  add constraint profiles_language_check check (
    language in (
      'Hinglish',
      'Hindi',
      'English',
      'Gujarati',
      'Marathi',
      'Bengali',
      'Tamil',
      'Telugu',
      'Kannada',
      'Malayalam',
      'Punjabi',
      'Odia'
    )
  );

commit;
