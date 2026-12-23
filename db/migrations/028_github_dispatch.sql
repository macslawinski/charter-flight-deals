-- 028_github_dispatch.sql: one function calls GitHub, so the repo URL and headers live in one place.
-- dispatch_ingest (migration 020) and retry_failed_ingest (026) send the same requests as before;
-- the workflow input is still called `itaka` (= all GitHub-run operators): GitHub rejects unknown
-- inputs, so renaming it would break the crons between the merge and the migration.

create or replace function public.github_dispatch(p_inputs jsonb)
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
    body := jsonb_build_object('ref', 'main', 'inputs', p_inputs));
end;
$$;

-- Holds the token: never callable through the public API.
revoke execute on function public.github_dispatch(jsonb) from public;
do $$
begin
  if exists (select 1 from pg_roles where rolname = 'anon') then  -- Supabase only
    revoke execute on function public.github_dispatch(jsonb) from anon, authenticated;
  end if;
end;
$$;

create or replace function public.dispatch_ingest(all_operators boolean)
returns bigint
language plpgsql
security definer
set search_path = ''
as $$
begin
  return public.github_dispatch(jsonb_build_object('itaka', all_operators::text));
end;
$$;

create or replace function public.retry_failed_ingest()
returns text[]
language plpgsql
security definer
set search_path = ''
as $$
declare
  due text[] := public.ingest_retry_due(now());
begin
  if cardinality(due) > 0 then
    perform public.github_dispatch(jsonb_build_object('sources', array_to_string(due, ' ')));
  end if;
  return due;
end;
$$;
