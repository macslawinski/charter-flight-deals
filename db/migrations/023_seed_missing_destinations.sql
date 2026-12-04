-- 023_seed_missing_destinations.sql: 22 destinations on sale on 2026-12-04 (mostly summer 2027
-- routes) that had no row in `destinations`, so they showed as bare IATA codes and fell back to
-- default_min_stay_days. Same zone rule as 003/007/019 (typical flight time from Poland:
-- short <= 3 h, medium <= 5.5 h, long <= 8 h, exotic > 8 h), estimated from scheduled times.

insert into destinations (iata, name, country, zone) values
    ('BCN', 'Barcelona',              'Hiszpania',  'short'),   -- ~2:50 WAW
    ('GRO', 'Girona',                 'Hiszpania',  'short'),   -- ~2:40
    ('PMI', 'Majorka',                'Hiszpania',  'short'),   -- ~3:00, like MAH
    ('BOJ', 'Burgas',                 'Bułgaria',   'short'),   -- ~2:00
    ('VAR', 'Warna',                  'Bułgaria',   'short'),   -- ~2:00
    ('CFU', 'Korfu',                  'Grecja',     'short'),   -- ~2:20
    ('GPA', 'Peloponez - Araxos',     'Grecja',     'short'),   -- ~2:30
    ('JTR', 'Santoryn',               'Grecja',     'short'),   -- ~2:45
    ('MJT', 'Lesbos - Mitylena',      'Grecja',     'short'),   -- ~2:30
    ('CTA', 'Sycylia - Katania',      'Włochy',     'short'),   -- ~2:40
    ('OLB', 'Sardynia - Olbia',       'Włochy',     'short'),   -- ~2:30
    ('SUF', 'Kalabria - Lamezia',     'Włochy',     'short'),   -- ~2:30
    ('DBV', 'Dubrownik',              'Chorwacja',  'short'),   -- ~1:50
    ('RJK', 'Rijeka',                 'Chorwacja',  'short'),   -- ~1:40
    ('SPU', 'Split',                  'Chorwacja',  'short'),   -- ~1:50
    ('TGD', 'Podgorica',              'Czarnogóra', 'short'),   -- ~1:50
    ('TIV', 'Tivat',                  'Czarnogóra', 'short'),   -- ~1:50
    ('CND', 'Konstanca',              'Rumunia',    'short'),   -- ~1:50
    ('IST', 'Stambuł',                'Turcja',     'short'),   -- ~2:20
    ('LCA', 'Larnaka',                'Cypr',       'medium'),  -- ~3:30
    ('CTG', 'Cartagena',              'Kolumbia',   'exotic'),  -- ~11 h
    ('GIG', 'Rio de Janeiro',         'Brazylia',   'exotic')   -- ~12 h
on conflict (iata) do nothing;
