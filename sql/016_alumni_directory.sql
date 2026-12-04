-- Adds the "All Alumni" list. Safe to re-run. It only creates or replaces one function and
-- does not change alumni_intake_responses or any other data.
-- Run it once in Supabase: SQL Editor > New query > paste this > Run.
begin;

create or replace function public.alumni_directory()
returns table (
  response_id uuid, full_name text, email text, is_speaker boolean,
  availability text, profile jsonb, tags jsonb)
language sql stable security invoker set search_path = '' as $$
  select
    r.id,
    r.full_name,
    r.email,
    -- Same rule the Speaker Bureau uses: picked a speaking type, or said yes to the speaker question.
    (exists (select 1 from public.speaker_search_tags sp
             where sp.response_id = r.id and sp.category = 'speaking_types')
     or coalesce(r.raw_answers->>'speaker_interest', '') ~* '^\s*yes'),
    r.raw_answers->>'availability',
    jsonb_build_object(
      'current_role', r.raw_answers->'current_role',
      'current_location', r.raw_answers->'current_location',
      'timezone', r.raw_answers->'timezone',
      'participation_years', r.raw_answers->'participation_years',
      'project', r.raw_answers->'project',
      'since_technovation', r.raw_answers->'since_technovation'),
    -- Every tag, grouped by category: {"skills": ["Python", ...], "languages": [...], ...}
    coalesce((select jsonb_object_agg(g.category, g.tags)
              from (select t.category, jsonb_agg(distinct t.tag order by t.tag) as tags
                    from public.speaker_search_tags t
                    where t.response_id = r.id
                    group by t.category) g), '{}'::jsonb)
  from public.alumni_intake_responses r
  order by lower(r.full_name), r.id;
$$;

revoke all on function public.alumni_directory() from public, anon, authenticated;
grant execute on function public.alumni_directory() to service_role;
notify pgrst, 'reload schema';
commit;
