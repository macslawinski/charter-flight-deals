-- 021_pg_net_schema.sql: register pg_net in `extensions`, not `public` (Supabase advisor
-- extension_in_public). pg_net can't be relocated, so drop + create; its functions stay in `net`.
do $$
begin
  if exists (select 1 from pg_extension where extname = 'pg_net') then
    drop extension pg_net;
    create extension pg_net schema extensions;
  end if;
end;
$$;
