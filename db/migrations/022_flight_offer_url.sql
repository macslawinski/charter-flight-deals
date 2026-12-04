-- 022_flight_offer_url.sql: the operator's page for this exact flight (r.pl, Itaka, TUI), so the
-- deals page can link straight to it instead of the operator's search. Display only; last run wins
-- (the ids inside can change between runs). Null where the operator gives no per-flight link.
alter table flights add column if not exists offer_url text;
