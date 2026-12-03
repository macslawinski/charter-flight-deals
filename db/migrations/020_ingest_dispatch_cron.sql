-- 020_ingest_dispatch_cron.sql: Supabase pg_cron is the clock for the ingest workflow.
-- GitHub's own `schedule` trigger silently skipped or delayed runs by hours (none at all from
-- 2026-12-02 05:48 to 2026-12-03 07:47 UTC), so pg_cron now calls ingest.yml's workflow_dispatch.
-- Needs the Vault secret 'github_dispatch_token': a fine-grained GitHub token limited to this repo,
-- permission "Actions: read and write". Responses land in net._http_response (204 = dispatched).

-- plpgsql so the body (net.*, vault.*) is not resolved at creation: local Postgres has neither.
create or replace function public.dispatch_ingest(all_operators boolean)
returns bigint
language plpgsql
security definer
set search_path = ''
as $$
declare
  token text := (select decrypted_secret from vault.decrypted_secrets
                 where name = 'github_dispatch_token');
begin
  if token is null then
    raise exception 'Vault secret github_dispatch_token is missing';
  end if;
  return net.http_post(
    url := 'https://api.github.com/repos/macslawinski/charter-flight-deals/actions/workflows/ingest.yml/dispatches',
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || token,
      'Accept', 'application/vnd.github+json',
      'User-Agent', 'charter-flight-deals-cron'),
    body := jsonb_build_object('ref', 'main',
                               'inputs', jsonb_build_object('itaka', all_operators::text)));
end;
$$;

-- Holds the token: never callable through the public API.
revoke execute on function public.dispatch_ingest(boolean) from public;

-- Supabase-only parts, so scripts/db_local.py still runs on plain Postgres.
do $$
begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    revoke execute on function public.dispatch_ingest(boolean) from anon, authenticated;
  end if;
  if exists (select 1 from pg_available_extensions where name = 'pg_cron')
     and exists (select 1 from pg_available_extensions where name = 'pg_net') then
    create extension if not exists pg_cron;
    create extension if not exists pg_net;
    -- UTC. 00:17 is the first run of a new Europe/Warsaw snapshot_date, so the new day's deals
    -- include every operator from the start.
    perform cron.schedule('ingest-all-operators', '17 0,16 * * *',
                          'select public.dispatch_ingest(true)');
    perform cron.schedule('ingest-rpl-only', '17 8 * * *',
                          'select public.dispatch_ingest(false)');
  end if;
end;
$$;
