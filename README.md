# Charter Flight Deals (PoC)

Darmowa aplikacja, która śledzi ceny **samych lotów czarterowych** (bez hoteli i pakietów) polskich
biur podróży i oznacza loty *naprawdę* tanie — z weryfikowalnym dowodem rabatu.
Obecny etap: **proof of concept z pięcioma operatorami — r.pl (Rainbow), Itaka, TUI, Exim Tours, Anex Tour**.
Zakres i reguły biznesowe: `CLAUDE.md`.

## Jak to działa

1. **Pobieranie** (`ingest/`) — r.pl trzy razy dziennie, pozostali dwa razy. Przebieg to od 1 zapytania
   (Exim) do ok. 210 (Itaka), z losową przerwą między nimi; przy 403 przebieg się zatrzymuje.
   Zegarem jest pg_cron w Supabase, który uruchamia GitHub Actions (`ingest.yml`) i co godzinę
   ponawia nieudane przebiegi. Anex blokuje serwery GitHuba, więc działa z domu jako dodatek
   Home Assistant (`homeassistant-addon/`).
2. **Zapis** (Postgres / Supabase) — surowa odpowiedź trafia do `raw_fetches` (14 dni),
   loty do `flights`, a dzienna cena do `price_snapshots` (cena za osobę w PLN, tam i z powrotem).
3. **Transformacja** (SQL) — mediana z 30 dni dla segmentu (operator + lotnisko wylotu + cel +
   miesiąc wylotu; każdy lot liczy się raz, swoją średnią ceną), filtr sensownej długości pobytu,
   reguła okazji: cena ≤ 85% mediany i ≤ 85% wcześniejszej średniej ceny tego samego lotu.
   Gdy biuro dolicza bagaż do każdej rezerwacji (TUI), wszystkie te ceny są liczone z bagażem.
4. **Strona** (`web/`) — statyczna lista okazji z dowodem, np.
   `1 249 zł ≤ 0,85 × 1 612 zł = 1 370 zł → 22,5% poniżej mediany (14 lotów, 312 obserwacji)`,
   oraz podstrony tras, lotnisk i porównań (spis: `web/README.md`).

Pierwsze okazje pojawią się dopiero po zebraniu historii cen (zimny start jest zamierzony).

## Szybki start

```powershell
python -m venv .venv
.venv\Scripts\activate              # Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
copy .env.example .env              # uzupełnij DATABASE_URL
git config core.hooksPath .githooks # raz na klon: hook blokuje commit z hasłem lub tokenem

pytest
python -m ingest.run --dry-run --from-file tests/fixtures/r_pl_sample.json
```

### Lokalna baza (Postgres 18)

```powershell
pg_ctl start -D "$env:USERPROFILE\scoop\apps\postgresql\current\data" -w
python scripts/db_local.py          # tworzy od nowa bazę cfd_local i wgrywa migracje
python -m ingest.run --from-file tests/fixtures/r_pl_sample.json `
    --database-url postgresql://postgres@localhost:5432/cfd_local
```

Testy bazy używają `cfd_local` i są pomijane, gdy Postgres nie działa. W CI baza jest zawsze.

## Uruchamianie pobierania

| Polecenie | Co robi |
|---|---|
| `python -m ingest.run --dry-run` | pobiera dane z r.pl, parsuje, niczego nie zapisuje |
| `python -m ingest.run --dry-run --save-raw data/r_pl_raw.json` | j.w. + zapisuje surowy plik |
| `python -m ingest.run --source tui` | inny operator: `itaka`, `tui`, `exim`, `anex` |
| `python -m ingest.last_minute --dry-run` | last minute z hotelem (r.pl, PoC): pobiera i parsuje, niczego nie zapisuje; `--source itaka_lm`, `exim_lm`, `sunfun_lm`, `tui_lm` albo `anex_lm` dla pozostałych biur |
| `gh variable set LAST_MINUTE_SOURCES --body "itaka_lm exim_lm sunfun_lm tui_lm"` | włącza te biura w produkcji (domyślnie wyłączone); wyłącza je `gh variable delete LAST_MINUTE_SOURCES`. Anex działa z dodatku w Home Assistant |
| `python -m ingest.run` | pobiera i zapisuje do bazy z `DATABASE_URL` |
| `python -m ingest.run --from-file plik.json` | zapisuje do bazy dane z zapisanego pliku |

Kody wyjścia: `0` OK, `1` błąd pobierania lub parsowania (przyczyna i surowe dane zostają
w `raw_fetches`), `2` brak konfiguracji, `3` pobieranie przerwane w trakcie, np. limit zapytań
lub 403 (zapisane to, co udało się pobrać).

## Struktura repo

| Ścieżka | Zawartość |
|---|---|
| `ingest/` | pakiet Pythona: konfiguracja, klient HTTP, parsery źródeł, zapis do bazy |
| `ingest/sources/` | po jednym module na operatora: pobieranie i mapowanie → `FlightOffer` |
| `config/sources.toml` | definicje endpointów (bez sekretów) |
| `db/migrations/` | numerowane migracje SQL — zastosowanej migracji się nie edytuje |
| `scripts/` | `export_deals.py` (baza → `deals.json`), `build_pages.py` (podstrony), `db_local.py`, `json_shape.py` |
| `web/` | statyczny frontend (Vercel), opis w `web/README.md` |
| `homeassistant-addon/` | pobieranie Anexa z domu; po zmianie kodu, którego używa Anex, trzeba uruchomić `deploy.ps1` i Rebuild (przypomina o tym job `data-health`) |
| `tests/` | testy parsera, zapisu do bazy i transformacji SQL |

Co dalej: `ROADMAP.md`. Operatorzy i notatki o ich endpointach: `docs/operators-plan.md`.

## Praca z gitem

Każda zmiana powstaje na osobnej gałęzi (`feat/...`, `fix/...`). Przed scaleniem do `main`
muszą przejść `ruff check .`, `pyright` i `pytest`.

## Uwagi prawne

Źródła operatorów są nieudokumentowane i używane tylko na potrzeby PoC. Przed publicznym startem
planujemy poprosić operatorów o zgodę lub oficjalny feed. Skrypt przedstawia się własnym
User-Agentem i nie obchodzi żadnych zabezpieczeń.
