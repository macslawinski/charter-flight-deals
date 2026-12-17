-- 026_ingest_hourly_retry.sql: when an operator's scheduled run fails (site API down, parse
-- error, truncated crawl), retry just that operator every hour until the next scheduled run.
-- Trigger: 2026-12-17 00:17 UTC, TUI gave up after 5 attempts on its first request, so the day had
-- no TUI prices or deals. Not retried: a recorded 403 (we're likely blocked: stop, don't push),
-- Anex (runs from the home add-on, not GitHub Actions), market fares (display-only).

-- Operators whose last scheduled run (pg_cron slots of migration 020) has no clean fetch yet.
-- Pure function of p_now so it is testable; slots are 00:17/16:17 UTC (+08:17 for r.pl).
create or replace function public.ingest_retry_due(p_now timestamptz)
returns text[]
language sql
stable
set search_path = ''
as $$
  with ops(op, hours) as (
    values ('r_pl', array[0, 8, 16]), ('itaka', array[0, 16]),
           ('tui', array[0, 16]), ('exim', array[0, 16])
  ),
  slot as (  -- latest slot that started at least 55 min ago (runs time out after 30)
    select op, max(s) as slot_at
    from ops, unnest(hours) h, generate_series(0, 1) back,
         lateral (select ((date_trunc('day', p_now at time zone 'UTC') - back * interval '1 day'
                           + h * interval '1 hour' + interval '17 minutes')
                          at time zone 'UTC') as s) t
    where s <= p_now - interval '55 minutes'
    group by op
  )
  select coalesce(array_agg(op order by op), '{}')
  from slot
  where not exists (  -- clean fetch since the slot: done
          select 1 from public.raw_fetches r
          where r.operator = slot.op and r.fetched_at >= slot.slot_at - interval '5 minutes'
            and r.fetched_at <= p_now
            and r.parse_ok and not coalesce((r.response->>'truncated')::boolean, false))
    and not exists (  -- blocked since the slot: stop until the next scheduled run
          select 1 from public.raw_fetches r
          where r.operator = slot.op and r.fetched_at >= slot.slot_at - interval '5 minutes'
            and r.fetched_at <= p_now
            and r.response->>'fetch_error' like '%403%');
$$;

-- Dispatches ingest.yml for the due operators only (input `sources`, space-separated).
create or replace function public.retry_failed_ingest()
returns text[]
language plpgsql
security definer
set search_path = ''
as $$
declare
  due text[] := public.ingest_retry_due(now());
  token text;
begin
  if cardinality(due) = 0 then
    return due;
  end if;
  token := (select decrypted_secret from vault.decrypted_secrets
            where name = 'github_dispatch_token');
  if token is null then
    raise exception 'Vault secret github_dispatch_token is missing';
  end if;
  perform net.http_post(
    url := 'https://api.github.com/repos/macslawinski/charter-flight-deals/actions/workflows/ingest.yml/dispatches',
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || token,
      'Accept', 'application/vnd.github+json',
      'User-Agent', 'charter-flight-deals-cron'),
    body := jsonb_build_object('ref', 'main',
                               'inputs', jsonb_build_object('sources', array_to_string(due, ' '))));
  return due;
end;
$$;

revoke execute on function public.ingest_retry_due(timestamptz) from public;
revoke execute on function public.retry_failed_ingest() from public;

do $$
begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    revoke execute on function public.ingest_retry_due(timestamptz) from anon, authenticated;
    revoke execute on function public.retry_failed_ingest() from anon, authenticated;
  end if;
  if exists (select 1 from pg_extension where extname = 'pg_cron') then
    -- Hourly at :17, skipping the scheduled hours so a retry never doubles a scheduled run.
    perform cron.schedule('ingest-retry-failed', '17 1-7,9-15,17-23 * * *',
                          'select public.retry_failed_ingest()');
  end if;
end;
$$;
