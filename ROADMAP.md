# ROADMAP: step by step (as of 2026-12-24)

Operational checklist for Product A (charter flight deals). Rules: `CLAUDE.md`. Owner: **U** = user,
**C** = Claude. Tick items off here when done. Product B ("Pieluchy i paszporty") lives in its own repo
`macslawinski/pieluchy-i-paszporty` since 2026-11-09 (`docs/repo-split-plan.md`).

## Ongoing
- [ ] C: regular `check-deals`: cron ran, no parse failures, flights/day stable per operator.
      Itaka has no snapshots for 2026-11-13…11-26 and 2026-12-02; watch for new gaps.
- [ ] C (next ~**2027-01-03**, then monthly; ask first, it deletes rows): `compact_old_prices` (migration 031).
      The free plan has 500 MB, shared with Product B; 238 MB used on 2026-12-24 after the first run, 310 MB on
      2026-12-28. The `data-health` job fails above 400 MB, expected 2027-01-02…01-07: then don't wait for the date.
- [ ] U (before **2027-03-03**): new `github_dispatch_token`; the `token-expiry` job fails 7 days ahead and
      says what to do.
- [ ] U: look at the private site and judge whether the deals make sense to a human.

## Next
- [x] C: threshold and window reviewed per operator on 2026-12-28; the user kept 15% / 30 days. Deals that day: 161
      (r.pl 34, Itaka 28, TUI 43, Exim 56); 281 at 10%, 93 at 20%; 120 with a 21-day window, 49 with 14 days.
      A separate recount with the median baseline gave the same 161. Of 768 deals from 12-03…12-21, 49% got
      cheaper still within a week and 11% dearer.
- [ ] C (~**2026-12-31**, after 7 days of history): check the first r.pl last-minute package deals.
- [x] U: packages from Itaka, Exim, Sun & Fun and TUI switched on 2026-12-24, Anex in the HA add-on
      (skill `last-minute-providers`); their first deals can appear ~2027-01-01.
- [ ] C (after **2027-01-31**): delete `_RULE` in `scripts/export_deals.py` and its test (pre-018 rows): the last
      such row is from 2026-12-01 and by then no window reaches it.
- [ ] U: Anex never yields a deal under the own-price-drop rule (fixed price grid): keep it as baseline
      data only, or show its flights another way? (They already appear on route pages and `/ten-sam-lot`.)
- [ ] U: pick a donation service (e.g. buycoffee.to) → C: set `donateUrl` in `web/public/app.js`
      (the link stays hidden while it is null).

## Before going public
- [ ] U: a contact address visitors may see -> C: set `contactEmail` in `web/public/app.js` ("Zła cena?" on every card
      and the contact line in `/jak-liczymy#prywatnosc` stay hidden while it is null).
- [ ] U: permission e-mails to Rainbow (r.pl), Itaka, TUI, Exim and Anex (and decide whether to ask about
      hotel facts).
- [ ] U: domain(s) and analytics; hosting decision (Vercel Hobby vs. Pro/Cloudflare) before any ads.
- [ ] C: hide the "Miejsce na reklamę" box in `web/public/index.html` until there are ads.
- [ ] Launch day, in this order:
  1. U: domain added to the Vercel project; `charter-flight-deals.vercel.app` redirects to it permanently (308),
     so that only one address gets indexed.
  2. C: `gh variable set SITE_URL --body https://<domain>`, then run `web.yml`. Nothing to change in code.
  3. U: switch Vercel protection off for A (now `ssoProtection: all`; until then search engines see nothing).
  4. C: check without login: `/`, `/robots.txt` and `/sitemap.xml` show the new domain, an unknown address gives 404.
  5. U: Google Search Console: "Domain" property, confirmed with a DNS TXT record, submit `/sitemap.xml`. Then Bing
     Webmaster Tools, import from Search Console.

## After going public: search traffic
- [ ] C (2 weeks after launch): Search Console, "Pages": which route pages are not indexed and why.
- [ ] C (6-8 weeks after launch): queries at positions 5-20: improve the title and first paragraph of those pages first.
- [ ] C (decide on the queries above): country pages (`/loty-do/egipt`). tanie-loty.com.pl and itaka.pl have them,
      we only have cities.
- [ ] U: links from other sites. What we have and others don't: `/kupic-czy-czekac` (own data on prices before
      departure), `/dlugie-weekendy`, `/ten-sam-lot`. Send them to travel blogs and groups; `/najlepsze-okazje` has a
      picture for posts.

## Done
- 2026-12-28: price statistics: `/statystyki` (flights that got cheaper or dearer, deals per day, prices per destination) and a
  price history chart on every `/loty-do/` page.
- 2026-12-27: audit fixes: a day without r.pl's prices is not shown yet, "gone" only after a full check, one odd response
  no longer ends a crawl (r.pl, last minute), price filter counts the bag, alert on database size.
- 2026-12-25: e-mail alert when Itaka, TUI or Exim flights are over 30 h old (job `data-health`, was `anex-health`);
  privacy section, "Zła cena?" link (hidden until there is a contact address).
- 2026-12-24: ready for search engines: the domain is one repository variable (`SITE_URL`), canonical link and site name
  on the home page, links to all destination pages, 404 page, no layout jump when the font loads.
- 2026-12-24: TUI's mandatory bag surcharge counts in the deal rule (table `bag_fees`, migration 032, PR #127).
- 2026-12-24: first `compact_old_prices` run on production, 311 → 238 MB (migration 031, PR #126).
- 2026-12-24: new pages (`/ten-sam-lot`, `/kupic-czy-czekac`, `/gdzie-polece`, `/dlugie-weekendy`,
  `/najlepsze-okazje`), one card per route, watch list, RSS per airport and destination, days of leave,
  filters kept in the address (PR #125). Page list: `web/README.md`.
- 2026-12-23: r.pl last-minute packages (PoC, migration 029, PR #123); Itaka, Exim and Sun & Fun coded but off
  (PR #124).
- 2026-12-23: ingest hardening: failed crawls recorded, stop on 403, bad routes isolated, `anex-health` alert,
  DB tests and pyright in CI (migrations 027, 028, PRs #121, #122).
- 2026-12-18: departure lead time as a filter, so last-minute flights can be hidden (PR #120; since PR #125 a
  choice between "I can go now" and "I need time"). The default still shows all.
- 2026-12-17: hourly retry of failed operator runs (migration 026, PR #119).
- 2026-12-13: deterministic tie-break when two operators sell a flight at the same price (PR #117).
- 2026-12-13: baseline = median of per-flight averages (migration 025, PR #114); a few expensive flights
  had pulled the mean up (r.pl WAW-SID: mean 2648 zł, median 1691 zł). Same day 161 → 167 deals.
- 2026-12-13: first deals for TUI (21) and Exim (2) checked; Anex 0: its prices never change (fixed
  grid, matches anextour.com.pl), so the own-price-drop rule can't fire. Not a bug.
- 2026-11-05…11-09: `min_history_days` = 7 (migration 010); Product B split into its own repo and Supabase
  project (B tables dropped in migration 017).
- 2+ weeks of cron without manual fixes (from 2026-11-04; one failure, fixed in PR #81).
- "Cheaper than the segment average" deals fixed by requiring the flight's own price to drop too
  (migration 018, 2026-12-02); no split of segments by stay length needed.
- Repo public, Itaka back to 2×/day; ingest triggered by Supabase pg_cron (migration 020).
- Operators added: TUI, Exim (2026-12-02), Anex (Home Assistant add-on at home).
- Donation link and ad slot placeholders on the page (definition of done).
- Deals page: sort by newest, "nowa" badge (PRs #98, #99).
- 2026-12-04: per-route preview images `/trasy/og/<slug>.png` (Pillow, `scripts/og_image.py`).
- 2026-12-04: SEO hubs `/loty-z/<miasto>` and `/loty-do/<cel>`, breadcrumbs (+ JSON-LD), related
  routes on every route page, genitive city names in titles.
- 2026-12-04: route pages `/trasy/<slug>` (every flight on sale, price calendar, month table; SEO),
  route index, RSS feed `/feed.xml`, sitemap + robots (`scripts/build_pages.py`, run in web.yml);
  22 missing destinations seeded (migration 023).
- 2026-12-04: deal archive (last 30 days, what happened to the price next) and a live worked
  example + FAQ in "Jak liczymy".
- 2026-12-04: deals page links straight to the flight (r.pl, Itaka, TUI; Exim and Anex since 2026-12-06; `flights.offer_url`, migration 022),
  filters (country, month, stay, max price), shareable card links. Seats left: no operator data.
- 2026-12-04: family deal alerts and "flying with kids" toggle dropped, not pursued (PR #102).
