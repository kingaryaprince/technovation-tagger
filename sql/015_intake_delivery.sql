-- Per-submission tagging and a durable first-digest reservation.
-- Apply before enabling intake-digest.yml. Existing intake data is unchanged.
begin;
create or replace function public.claim_alumni_tagging_by_id(p_id uuid)
returns setof public.alumni_intake_responses
language plpgsql security invoker set search_path = '' as $$
begin
  update public.alumni_intake_responses
    set tagging_status='failed', last_error='LeaseExpired', lease_token=null, lease_until=null
    where id=p_id and tagging_status='processing' and lease_until<now() and attempts>=3;
  return query
  with candidate as (
    select id from public.alumni_intake_responses
    where id=p_id and attempts<3 and (tagging_status='pending'
      or (tagging_status='processing' and lease_until<now()))
    for update skip locked
  )
  update public.alumni_intake_responses as job
    set tagging_status='processing', attempts=job.attempts+1,
      lease_token=gen_random_uuid(), lease_until=now()+interval '10 minutes', updated_at=now()
    from candidate where job.id=candidate.id returning job.*;
end $$;
revoke all on function public.claim_alumni_tagging_by_id(uuid) from public, anon, authenticated;
grant execute on function public.claim_alumni_tagging_by_id(uuid) to service_role;

-- A reservation survives timeouts or process crashes. Ambiguous SMTP attempts need
-- manual review rather than automatically risking a duplicate email.
create table if not exists public.intake_digest_attempts (
  response_id uuid primary key references public.alumni_intake_responses(id) on delete cascade,
  revision integer not null,
  status text not null check(status in ('sending','sent','review_required')),
  message_id text not null,
  error_class text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
alter table public.intake_digest_attempts enable row level security;
revoke all on public.intake_digest_attempts from public, anon, authenticated;
grant select, insert, update on public.intake_digest_attempts to service_role;
create or replace function public.reserve_intake_digest(p_id uuid, p_revision integer, p_message_id text)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare n integer;
begin
  -- Lock this profile while checking its current revision and delivery history.
  perform 1 from public.alumni_intake_responses a
    where a.id=p_id and a.revision=p_revision and a.tagging_status='completed'
    for update;
  if not found then return false; end if;
  if exists(select 1 from public.digest_deliveries where response_id=p_id)
    or exists(select 1 from public.digest_unsubscribes u join public.alumni_intake_responses a
      on lower(a.email)=u.email where a.id=p_id) then return false; end if;
  insert into public.intake_digest_attempts(response_id, revision, status, message_id)
    values(p_id,p_revision,'sending',p_message_id) on conflict do nothing;
  get diagnostics n=row_count;
  return n=1;
end $$;
revoke all on function public.reserve_intake_digest(uuid,integer,text) from public, anon, authenticated;
grant execute on function public.reserve_intake_digest(uuid,integer,text) to service_role;
notify pgrst, 'reload schema';
commit;
