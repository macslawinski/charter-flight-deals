# ROADMAP: step by step (as of 2026-12-13)

Operational checklist for Product A (charter flight deals). Rules: `CLAUDE.md`. Owner: **U** = user,
**C** = Claude. Tick items off here when done. Product B ("Pieluchy i paszporty") lives in its own repo
`macslawinski/pieluchy-i-paszporty` since 2026-11-09 (`docs/repo-split-plan.md`).

## Ongoing
- [ ] C: regular `check-deals`: cron ran, no parse failures, flights/day stable per operator.
      Itaka has no snapshots for 2026-11-13…11-26 and 2026-12-02; watch for new gaps.
- [ ] U: look at the private site and judge whether the deals make sense to a human.

## Next
- [ ] C (~**2026-12-27**, once the Itaka gap leaves the 30-day window): re-tune `discount_threshold` /
      `window_days` per operator, and check the median baseline (since 2026-12-13); you decide on changes.
      First pass on 2026-12-04 kept 15% / 30 days (r.pl: 90 deals at 15%, 70 at 20%; 74% of deals depart
      within 14 days).
- [ ] U: decide whether last-minute deals should dominate the list (e.g. a "departs in 2+ weeks" filter).
- [ ] U: Anex never yields a deal under the own-price-drop rule (fixed price grid): keep it as baseline
      data only, or show its flights another way?
- [ ] C (minor): same flight at the same price from two operators: the export keeps whichever card comes
      first; make the tie-break deterministic.
- [ ] U: pick a donation service (e.g. buycoffee.to) → C: set `donateUrl` in `web/public/app.js`
      (the link stays hidden while it is null).

## Before going public
- [ ] U: permission e-mails to Rainbow (r.pl), Itaka, TUI, Exim and Anex (and decide whether to ask about
      hotel facts).
- [ ] U: domain(s) and analytics; hosting decision (Vercel Hobby vs. Pro/Cloudflare) before any ads.
- [ ] U: switch Vercel protection off for A when ready (now `ssoProtection: all`).

## Done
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
  22 missing destinations seeded (migration 023). Set `SITE_URL` once a domain exists
  (and the og:image URL in `web/public/index.html`).
- 2026-12-04: deal archive (last 30 days, what happened to the price next) and a live worked
  example + FAQ in "Jak liczymy".
- 2026-12-04: deals page links straight to the flight (r.pl, Itaka, TUI; Exim and Anex since 2026-12-06; `flights.offer_url`, migration 022),
  filters (country, month, stay, max price), shareable card links. Seats left: no operator data.
- 2026-12-04: family deal alerts and "flying with kids" toggle dropped, not pursued (PR #102).
