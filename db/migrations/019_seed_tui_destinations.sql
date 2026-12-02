-- 019_seed_tui_destinations.sql: TUI charter destinations missing from `destinations` (seen 2026-12-02).
-- Same zone rule as 003/007 (median outbound flight time from Poland: short <= 3 h, medium <= 5.5 h,
-- long <= 8 h, exotic > 8 h). The other 16 TUI destinations were already seeded.

insert into destinations (iata, name, country, zone) values
    ('SSH', 'Szarm el-Szejk', 'Egipt', 'medium')   -- 4:35 KTW (n=34)
on conflict (iata) do nothing;
