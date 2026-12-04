-- Adds internal staff notes on alumni profiles. Safe to re-run. It creates one new table
-- (alumni_notes) and three functions. It does not change any existing data.
-- Run it once in Supabase: SQL Editor > New query > paste this > Run.
begin;

create table if not exists public.alumni_notes (
  id          uuid primary key default gen_random_uuid(),
  response_id uuid not null references public.alumni_intake_responses(id) on delete cascade,
  author      text not null check (char_length(btrim(author)) between 1 and 60),
  body        text not null check (char_length(btrim(body)) between 1 and 2000),
  created_at  timestamptz not null default now()
);
create index if not exists alumni_notes_response_idx on public.alumni_notes (response_id, created_at desc);

-- Locked down: only the server (the service_role key) can touch notes. The public site key cannot.
alter table public.alumni_notes enable row level security;
revoke all on public.alumni_notes from public, anon, authenticated;
grant all on public.alumni_notes to service_role;

create or replace function public.list_notes()
returns table (id uuid, response_id uuid, author text, body text, created_at timestamptz)
language sql stable security invoker set search_path = '' as $$
  select n.id, n.response_id, n.author, n.body, n.created_at
  from public.alumni_notes n order by n.created_at desc;
$$;

create or replace function public.add_note(p_response_id uuid, p_author text, p_body text)
returns table (id uuid, response_id uuid, author text, body text, created_at timestamptz)
language sql volatile security invoker set search_path = '' as $$
  insert into public.alumni_notes (response_id, author, body)
  values (p_response_id, btrim(p_author), btrim(p_body))
  returning id, response_id, author, body, created_at;
$$;

-- Returns the id that was deleted (or nothing if it was already gone).
create or replace function public.delete_note(p_id uuid)
returns uuid
language sql volatile security invoker set search_path = '' as $$
  with d as (delete from public.alumni_notes where id = p_id returning id)
  select id from d;
$$;

revoke all on function public.list_notes() from public, anon, authenticated;
revoke all on function public.add_note(uuid, text, text) from public, anon, authenticated;
revoke all on function public.delete_note(uuid) from public, anon, authenticated;
grant execute on function public.list_notes() to service_role;
grant execute on function public.add_note(uuid, text, text) to service_role;
grant execute on function public.delete_note(uuid) to service_role;
notify pgrst, 'reload schema';
commit;
