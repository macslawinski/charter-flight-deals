-- 030_seed_missing_names.sql: destinations sold in November-December 2026 that had no row, so they
-- showed as bare IATA codes and fell back to default_min_stay_days. Zone rule as in 003/007/019/023
-- (typical flight time from Poland).

insert into destinations (iata, name, country, zone) values
    ('FCO', 'Rzym',      'Włochy',    'short'),   -- ~2:20
    ('MLA', 'Malta',     'Malta',     'short'),   -- ~3:00
    ('ZAG', 'Zagrzeb',   'Chorwacja', 'short'),   -- ~1:30
    ('DEL', 'Delhi',     'Indie',     'long'),    -- ~7:30
    ('CEB', 'Cebu',      'Filipiny',  'exotic')   -- ~14 h
on conflict (iata) do nothing;

-- Sold and known as the island; Espargos is only the town next to the airport.
-- This changes the addresses of its route pages (/trasy/...-sal-sid).
update destinations set name = 'Sal' where iata = 'SID' and name = 'Espargos';

-- Formerly Azur Air Ukraine; charter carrier, so never a reference price. Code SE stays unlisted:
-- we could not confirm which airline it is.
insert into airlines (iata, name, is_charter) values ('QU', 'Skyline Express', true)
on conflict (iata) do nothing;
