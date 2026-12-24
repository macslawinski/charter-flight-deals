# Ideas: making the site more interesting for visitors

Written 2026-12-23. A list to choose from, not a plan.

**Status 2026-12-24** (PRs #125, #126), the tables below are unchanged:
- **Done:** 1–8, 10–13, 16–18, old prices (`compact_old_prices`, migration 031), missing names (migration 030,
  except airline SE, which we could not identify), install on the phone.
- **Partly:** 14, only the checked bag (`ingest/baggage.py`); cabin bag and meal not checked.
- **Open:** 9, 15, 19, 20 (coded, off), 21, 22, 23, the "Wrong price?" link.

Figures come from the production database on 2026-12-23 (about seven weeks of prices, one season).

**Size:** S = page or export only, data already there. M = new SQL or a new page. L = new data source or service.
**Needs you** = a decision outside the current PoC scope, or something only the owner can do.

## Start here
| # | Idea | Why visitors care | Evidence in our data | Size |
|---|---|---|---|---|
| 1 | **Same flight, cheaper elsewhere**: a page listing flights that several operators sell at different prices | Same seat, same plane, less money; nobody has to understand a baseline | 1,110 flights (same number, route and dates) are sold by 2+ operators; the median gap is 481 zł, and 792 differ by 300 zł or more | M |
| 2 | **Buy now or wait?**: how the price of a route usually moves in the last weeks before departure | Answers the question everyone has | r.pl, 347 flights followed from 3–4 weeks before departure: 22% were no longer on sale in the last 3 days; of the rest, 69% got at least 15% cheaper and 2% dearer | M |
| 3 | **Remember my airport**: keep filters in the address and on the device | People fly from one or two airports; today the filters are lost on every visit and cannot be shared | Deals by airport: Warsaw 83, Katowice 82, Poznań 39, Gdańsk 19, Wrocław 19 | S |
| 4 | **Group deals by route**: one card "Katowice – Hurghada, 12 dates from X zł" that opens the dates | A shorter list with more variety | 251 deals cover only 57 routes; one route alone has 30 | S |

Check before building:
- **1:** compare what each price includes (baggage, airport fees) on a few flights per operator. Anex's fixed price
  grid widens the gap, so show pairs and not one average. Today this appears only as a line on a deal card (`also()`).
- **2:** show the risk next to the gain: "22 of 100 were gone". Not a forecast, one season only, and per operator:
  for TUI only 10 flights qualify
  (5 gone, 4 dearer), too few to say anything.

## Finding a trip
| # | Idea | Notes | Size |
|---|---|---|---|
| 5 | **Where can I go for X zł?**: budget + airport + month → cheapest destinations, all flights and not only deals | Route pages already hold every flight; this is the view across routes | M |
| 6 | **Days of leave needed** on each card and as a filter | A 7-day trip costs 4, 5 or 6 working days depending on dates and public holidays (25 / 48 / 52 of today's 125 such deals) | S |
| 7 | **Two entrances: "I can leave now" and "I need time to plan"** | 100 of 251 deals leave within 14 days, only 32 in more than 30. The filter exists but is easy to miss. Also answers the open question in `ROADMAP.md` | S |
| 8 | **Long weekends**: ready-made lists for May, Corpus Christi, November | One static page each, also useful for search engines | S |
| 9 | **Map of deals** from the chosen airport | Attractive, but the list must stay the main view (phones, accessibility) | M |

## Trust and context
| # | Idea | Notes | Size |
|---|---|---|---|
| 10 | **"Lowest price since we started watching"** badge | 55 of 251 deals are below every earlier price of that flight today. State the date we started | S |
| 11 | **How long do such deals last?** on the card | Median 5 days at r.pl, 4 at Itaka, 3 at Exim, 2 at TUI; a third of TUI and Exim deals last one day | S |
| 12 | **Our track record** near the top of the page | The archive already counts what happened after each deal; one sentence would earn more trust than the formula | S |
| 13 | **Simpler first screen**: "usually 2,100 zł, today 1,490 zł", formula one tap away | Keep the full proof, it is what makes the site different | S |
| 14 | **What is included**: baggage, cabin bag, meal per operator, with the date we checked | Same check as for idea 1. Unknown stays "unknown" | M |
| 15 | **Good to know about the destination**: usual temperature that month, ID card or passport, visa | Official or openly licensed sources only, each with its date; wrong entry rules do real harm | M |

## Reasons to come back
| # | Idea | Notes | Size |
|---|---|---|---|
| 16 | **Watch list without an account**: star a flight or route, see on the next visit what changed | Stored on the visitor's device only | S |
| 17 | **RSS per airport and per destination** | One feed for everything exists; splitting it needs no new service | S |
| 18 | **Deal of the day / five best of the week**: a generated page with a ready picture to share | `scripts/og_image.py` already draws pictures. Pick by a published rule, never by hand | S |
| 19 | **Telegram channel or e-mail digest** | **Needs you:** alerts are out of scope today, and e-mail brings consent and personal data. A one-way channel per airport is the lightest version. Only after going public | L |

## Packages (flight + hotel)
| # | Idea | Notes | Size |
|---|---|---|---|
| 20 | **Switch on Itaka, Exim and Sun & Fun** | Code is on `main`, off. More offers, first deals after 7 days. **Needs you:** one command, see skill `last-minute-providers` | S |
| 21 | **Package cheaper than the flight alone** | Would be our most surprising list. Not checked: packages have no airport code for the destination, so they must be matched first | M |

## Content that brings visitors from search engines
| # | Idea | Notes | Size |
|---|---|---|---|
| 22 | **Cheapest month to fly to X** on destination pages | Useful after about a year of prices; until then say which months we cover | M |
| 23 | **Who really cuts prices?**: a monthly comparison of operators from our own data | Facts and method only, no verdicts about companies. Do it after the permission e-mails | M |

## Foundations
- **Old prices:** the database is at 309 of 500 MB. Decide on deleting daily prices older than 60 days, or keep a small
  monthly summary first; ideas 2, 10 and 22 need long history, so **the summary should come before any deletion**.
- **"Wrong price?" link** on each card, so visitors report errors. **Needs you:** a contact address.
- **Missing names:** destinations CEB, DEL, FCO, MLA, ZAG and airlines QU, SE.
- **Install on the phone** (web app manifest): small, and useful once 3 and 16 exist.
- **Measure first:** before building many of these, check in Vercel Analytics what visitors open. While the site is
  private there is nothing to measure, so the order above is judgement, not usage data.

## Not proposed on purpose
- Family alerts and a "flying with kids" switch: dropped by the owner on 2026-12-04.
- Ryanair, Wizz or Google Flights prices by scraping: legal sources only.
- Ads and affiliate links: on hold until testing ends.
- User accounts: ideas 3 and 16 give most of the benefit without storing anyone's data.
- "Only 3 seats left" or countdowns: we have no seat data, and pressure would undo the trust the proof builds.

## Suggested order
3 → 4 → 1 (after the baggage check) → 2 → 10 and 11. The first two make every later idea easier to use; 1 needs all
operators side by side and 2 needs the price history, which is what we have and a single operator's site does not show.
