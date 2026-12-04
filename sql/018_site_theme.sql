-- Saves the site colors once for all staff. Safe to re-run. It creates one small table (site_theme)
-- and three functions. It does not change any alumni data. If you ran an earlier version, run this one too:
-- it adds the new Background color.
-- Run it once in Supabase: SQL Editor > New query > paste this > Run.
begin;

create table if not exists public.site_theme (
  key        text primary key,
  value      text not null check (value ~ '^#[0-9a-f]{6}$'),
  updated_at timestamptz not null default now()
);

-- The list of colors that can be saved. Re-running this file updates the list (it now includes 'background').
alter table public.site_theme drop constraint if exists site_theme_key_check;
alter table public.site_theme add constraint site_theme_key_check
  check (key in ('accent', 'lime', 'coral', 'sky', 'link', 'background', 'banner'));

-- Locked down: only the server (the service_role key) can touch it.
alter table public.site_theme enable row level security;
revoke all on public.site_theme from public, anon, authenticated;
grant all on public.site_theme to service_role;

create or replace function public.get_theme()
returns table (key text, value text)
language sql stable security invoker set search_path = '' as $$
  select t.key, t.value from public.site_theme t;
$$;

-- Saves one color and returns it.
create or replace function public.set_theme(p_key text, p_value text)
returns text
language sql volatile security invoker set search_path = '' as $$
  insert into public.site_theme (key, value) values (p_key, lower(p_value))
  on conflict (key) do update set value = excluded.value, updated_at = now()
  returning value;
$$;

-- Puts one color back to the Technovation default (or all of them when p_key is empty). Returns how many were reset.
create or replace function public.reset_theme(p_key text default null)
returns integer
language sql volatile security invoker set search_path = '' as $$
  with d as (delete from public.site_theme where p_key is null or key = p_key returning 1)
  select count(*)::integer from d;
$$;

revoke all on function public.get_theme() from public, anon, authenticated;
revoke all on function public.set_theme(text, text) from public, anon, authenticated;
revoke all on function public.reset_theme(text) from public, anon, authenticated;
grant execute on function public.get_theme() to service_role;
grant execute on function public.set_theme(text, text) to service_role;
grant execute on function public.reset_theme(text) to service_role;
notify pgrst, 'reload schema';
commit;
