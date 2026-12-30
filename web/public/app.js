// Czarterowe okazje: renders deals.json (scripts/export_deals.py). No framework, no build.
// All data goes into the DOM via textContent, never innerHTML.

import { d, dayMonth, days, el, money, num, pct, plural, recall, remember } from "./lib.js";
import { showWatched, watchButton } from "./watch.js";

const CONFIG = {
  donateUrl: null,          // e.g. "https://buycoffee.to/<name>"; the link stays hidden while null
  contactEmail: null,       // shown to visitors; "Zła cena?" and the contact line stay hidden while null
  // Per operator (deal.operator): display name, booking page, and when its data counts as stale
  // (one missed run plus queue delay: r.pl runs every 8 h, Itaka, TUI and Exim at 00:17 and 16:17 UTC).
  operators: {
    r_pl: { name: "r.pl", url: "https://r.pl/bilety-czarterowe", staleAfterHours: 20 },
    itaka: { name: "Itaka", url: "https://www.itaka.pl/bilety-lotnicze/", staleAfterHours: 30 },
    tui: { name: "TUI", url: "https://www.tui.pl/wyszukiwarka-lotow", staleAfterHours: 30 },
    exim: { name: "Exim Tours", url: "https://www.exim.pl/bilety-lotnicze", staleAfterHours: 30 },
    anex: { name: "Anex Tour", url: "https://anextour.com.pl/search/avia", staleAfterHours: 30 },
    sunfun: { name: "Sun & Fun", url: "https://www.sunfun.pl/last-minute/", staleAfterHours: 30 },  // packages only
  },
};
const operatorInfo = (code) => CONFIG.operators[code] ?? { name: code, url: null, staleAfterHours: 20 };

const fullDate = new Intl.DateTimeFormat("pl-PL", { day: "numeric", month: "short", year: "numeric" });
const dateTime = new Intl.DateTimeFormat("pl-PL", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });

const $ = (sel) => document.querySelector(sel);
// Link to this exact flight at the operator when the export has one (https only: it comes from their data).
const offerUrl = (x) => (typeof x.offer_url === "string" && x.offer_url.startsWith("https://") ? x.offer_url : null);
const cardId = (deal) => `lot-${deal.flight_key.replace(/[^A-Za-z0-9-]/g, "_")}`;
// Name of the baseline statistic (pipeline_params.baseline_stat); set once deals.json is loaded.
const STAT_WORDS = {
  avg: { nom: "średnia", Nom: "Średnia", gen: "średniej", acc: "średnią", ins: "średnią" },
  median: { nom: "mediana", Nom: "Mediana", gen: "mediany", acc: "medianę", ins: "medianą" },
};
let stat = STAT_WORDS.avg;

function dataSource() {
  // ?src=../dev/sample-deals.json for local previews only; production always reads deals.json.
  const src = new URLSearchParams(location.search).get("src");
  const local = ["localhost", "127.0.0.1"].includes(location.hostname);
  return local && src && /^[\w./-]+\.json$/.test(src) ? src : "deals.json";
}

async function load() {
  const res = await fetch(dataSource(), { cache: "no-cache" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

// ---------- status ----------

function renderStatus(data) {
  const s = data.status;
  const box = $("#status");
  box.replaceChildren();

  // Freshness per operator: one operator's outage must not hide behind the other's fresh data.
  const ops = (s.operators ?? []).map((o) => {
    const info = operatorInfo(o.operator);
    const at = o.last_successful_fetch ? new Date(o.last_successful_fetch) : null;
    const old = !at || Date.now() - at.getTime() > info.staleAfterHours * 3600e3;
    return { ...o, info, at, old };
  });
  const staleOps = ops.filter((o) => o.old);
  const stale = ops.length === 0 || staleOps.length > 0;
  box.classList.toggle("stale", stale);

  const checks = ops.filter((o) => o.at).map((o) => `${o.info.name} ${dateTime.format(o.at)}`);
  const meta = el("p", { class: "meta" },
    checks.length ? `Ostatnie sprawdzenie cen: ${checks.join(", ")}. ` : "",
    `Śledzimy ${num.format(s.flights_priced ?? 0)} lotów.`);

  if (data.deals.length) {
    box.append(
      el("h2", {}, dealsHeadline(data.deals.length, byRoute(data.deals).length)),
      el("p", {}, `Ceny z ${fullDate.format(d(data.as_of))}, porównane z ${stat.ins} z ${data.params.window_days} poprzednich dni.`),
      trackRecord(data.after_deal),
      meta,
    );
  } else if ((s.segments_with_baseline ?? 0) === 0) {
    const window = data.params.window_days;
    const hist = s.history_days ?? 0;
    box.append(
      el("h2", {}, "Zbieramy historię cen"),
      el("p", {}, `Ceny sprawdzamy od ${s.first_snapshot_date ? fullDate.format(d(s.first_snapshot_date)) : "niedawna"}. ` +
        "Okazję ogłaszamy dopiero, gdy mamy z czym porównać dzisiejszą cenę: potrzebujemy cen co najmniej " +
        `${data.params.min_baseline_flights} podobnych lotów z co najmniej ${data.params.min_history_days ?? 7} poprzednich dni.`),
      progressRow("Dni historii", hist, window, `${hist} z ${window}`),
      progressRow("Trasy gotowe do porównania", s.segments_with_baseline ?? 0, s.segments_upcoming || 1,
        `${num.format(s.segments_with_baseline ?? 0)} z ${num.format(s.segments_upcoming ?? 0)}`),
      meta,
    );
  } else {
    box.append(
      el("h2", {}, "Dziś bez okazji"),
      el("p", {}, `Żaden lot nie kosztuje dziś co najmniej ${pct.format(data.params.discount_threshold * 100)}% mniej niż ${stat.nom}. ` +
        `Porównujemy ${num.format(s.segments_with_baseline)} tras; ceny sprawdzamy kilka razy dziennie.`),
      meta,
    );
  }
  if (stale) {
    const who = staleOps.length && staleOps.length < ops.length
      ? ` dla ${staleOps.map((o) => o.info.name).join(", ")}` : "";
    box.append(el("p", {}, `Dane${who} mogą być nieaktualne, bo ostatni raz sprawdziliśmy ceny dawno temu. Przed zakupem sprawdź cenę u organizatora.`));
  }
}

// Did our deals hold? All operators together, three days after the deal was first shown.
function trackRecord(stats) {
  const s = { n: 0, gone: 0, dearer: 0 };
  for (const x of stats ?? []) if (x.days === 3) for (const k of Object.keys(s)) s[k] += x[k];
  if (s.n < MIN_OUTCOMES) return null;
  return el("p", {}, `Jak sprawdziły się okazje z ostatnich 60 dni (${num.format(s.n)})? Po trzech dniach ${share(s.gone, s.n)} zniknęło z oferty, ` +
    `${share(s.dearer, s.n)} zdrożało, a ${share(s.n - s.gone - s.dearer, s.n)} nadal kosztowało tyle samo lub mniej.`);
}

const dealsHeadline = (n, routes) =>
  `Dziś ${plural(n, "okazja", "okazje", "okazji")} na ${num.format(routes)} ${routes === 1 ? "trasie" : "trasach"}`;

function progressRow(label, value, max, text) {
  const share = Math.max(0, Math.min(1, value / max));
  return el("div", { class: "progress-row" },
    el("span", {}, label),
    el("div", { class: "bar", role: "presentation" }, el("span", { style: { width: `${share * 100}%` } })),
    el("output", {}, text));
}

// ---------- deals ----------

// The deal rule counts a bag the operator adds to every booking (TUI, migration 032), so the proof shows
// all its prices with that bag. The card itself keeps the price the operator lists.
function proofPrices(deal) {
  if (!deal.bag_fee) return deal;
  const add = (v) => (v == null ? v : v + deal.bag_fee);
  const out = { ...deal, history: deal.history?.map((p) => ({ ...p, price: add(p.price), segment_avg: add(p.segment_avg) })) };
  for (const k of ["current_price", "baseline_used", "baseline_avg", "baseline_median", "threshold_price", "own_avg"]) out[k] = add(deal[k]);
  return out;
}

const bagNote = (deal) => (deal.bag_fee
  ? `Wszystkie ceny w wyliczeniu są z bagażem rejestrowanym (+ ${money(deal.bag_fee)}), bo ${operatorInfo(deal.operator).name} dolicza go do każdej rezerwacji.` : null);

function ruler(deal) {
  const lo = Math.min(deal.current_price, deal.threshold_price) * 0.9;
  const hi = deal.baseline_used * 1.12;  // room for the centered average label near the right edge
  const x = (v) => `${((v - lo) / (hi - lo)) * 100}%`;
  const label = `${stat.Nom} ${money(deal.baseline_used)}, próg ${money(deal.threshold_price)}, cena dziś ${money(deal.current_price)}`;
  return el("div", { class: "ruler", role: "img", "aria-label": label },
    el("div", { class: "axis" }),
    el("div", { class: "zone", style: { left: "0", width: x(deal.threshold_price) } }),
    el("div", { class: "mark avg", style: { left: x(deal.baseline_used) } }),
    el("div", { class: "mark thr", style: { left: x(deal.threshold_price) } }),
    el("span", { class: "lbl avg", style: { left: x(deal.baseline_used) } }, `${stat.nom} ${money(deal.baseline_used)}`),
    el("span", { class: "lbl thr", style: { left: x(deal.threshold_price) } }, `próg ${money(deal.threshold_price)}`),
    el("div", { class: "dot", style: { left: x(deal.current_price), "--from": x(deal.baseline_used) } }));
}

function equation(deal, params) {
  const factor = num.format(1 - params.discount_threshold);
  return el("p", { class: "proof eq" },
    el("span", { class: "ok" }, money(deal.current_price)),
    ` ≤ ${factor} × ${money(deal.baseline_used)} (${stat.nom}) = ${money(deal.threshold_price)}`);
}

function proof(deal, params) {
  const other = params.baseline_stat === "median"
    ? `średnia ${money(deal.baseline_avg)}` : `mediana ${money(deal.baseline_median)}`;
  return el("p", { class: "proof" },
    el("span", { class: "src" },
      `${pct.format(deal.discount_pct)}% poniżej ${stat.gen} ` +
      `(${other}). Policzone z ${deal.baseline_flights} lotów i ${num.format(deal.baseline_obs)} odczytów cen ` +
      `z dni ${fullDate.format(d(deal.window_start))} – ${fullDate.format(d(deal.window_end))}.`),
    deal.own_avg == null ? null : el("span", { class: "src own" },  // null only in pre-018 exports
      `Ten sam lot kosztował w tym czasie średnio ${money(deal.own_avg)}, dziś jest tańszy o ` +
      `${pct.format(deal.own_drop_pct)}%.`));
}

// ---------- price history chart ----------
// This flight's daily price vs. the plain daily average of its segment, with the baseline and the
// threshold as reference lines. Drawn at the container's real width (no viewBox scaling, so text
// and dots keep their size on phones) and redrawn on resize.

const SVG_NS = "http://www.w3.org/2000/svg";
function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  for (const c of children) if (c != null) node.append(c);
  return node;
}

const chartResize = new ResizeObserver((entries) => {
  for (const e of entries) {
    if (!e.target.isConnected) { chartResize.unobserve(e.target); continue; }
    const w = Math.round(e.contentRect.width);
    if (w > 0 && w !== e.target._w) { e.target._w = w; drawHistory(e.target, w); }
  }
});

function historyChart(deal) {
  const h = (deal.history ?? []).filter((p) => p.segment_avg != null);
  if (h.length < 2) return null;
  const seen = h.filter((p) => p.price != null).length;
  const plot = el("div", { class: "plot", role: "img",
    "aria-label": `Wykres ceny tego lotu z ${seen} dni na tle średniej ceny na trasie; szczegóły w tabeli.` });
  plot._deal = { ...deal, history: h };
  chartResize.observe(plot);
  const swatch = (cls) => el("span", { class: `sw ${cls}`, "aria-hidden": "true" });
  return el("figure", { class: "history" },
    el("figcaption", {},
      el("span", {}, swatch("flight"), "ten lot"),
      el("span", {}, swatch("seg"), "średnia wszystkich lotów na tej trasie z wylotem w tym samym miesiącu")),
    plot,
    el("table", { class: "sr-only" },
      el("caption", {}, "Ceny dzienne"),
      el("thead", {}, el("tr", {}, el("th", {}, "Dzień"), el("th", {}, "Ten lot"), el("th", {}, "Średnia trasy"))),
      el("tbody", {}, h.map((p) => el("tr", {},
        el("td", {}, fullDate.format(d(p.date))),
        el("td", {}, p.price == null ? "brak oferty" : money(p.price)),
        el("td", {}, `${money(p.segment_avg)} (${plural(p.segment_flights, "lot", "loty", "lotów")})`))))));
}

function drawHistory(plot, W) {
  const deal = plot._deal;
  const h = deal.history;
  const H = 150, m = { t: 10, r: 116, b: 22, l: 4 };
  const day0 = d(h[0].date).getTime(), dayN = d(h.at(-1).date).getTime();
  const x = (iso) => m.l + ((d(iso).getTime() - day0) / (dayN - day0)) * (W - m.l - m.r);
  const vals = h.flatMap((p) => [p.price, p.segment_avg]).filter((v) => v != null)
    .concat(deal.baseline_used, deal.threshold_price);
  const lo = Math.min(...vals), hi = Math.max(...vals), pad = (hi - lo) * 0.08 || hi * 0.05;
  const y = (v) => m.t + (1 - (v - (lo - pad)) / (hi - lo + 2 * pad)) * (H - m.t - m.b);
  const right = W - m.r;

  // Flight line breaks on days without an offer; isolated days still get a dot.
  const runs = [];
  for (const p of h) {
    if (p.price == null) { if (runs.at(-1)?.length) runs.push([]); continue; }
    if (!runs.length) runs.push([]);
    runs.at(-1).push(p);
  }
  const path = (pts, key) => pts.map((p, i) => `${i ? "L" : "M"}${x(p.date).toFixed(1)},${y(p[key]).toFixed(1)}`).join("");
  const last = h.at(-1);
  // Baseline sits above the threshold; keep their labels at least 13 px apart so they don't overlap.
  const yB = y(deal.baseline_used), yT = y(deal.threshold_price), mid = (yB + yT) / 2;
  const lblY = { avg: Math.min(yB, mid - 6.5), thr: Math.max(yT, mid + 6.5) };
  const refLine = (v, cls, text) => [
    svg("line", { class: `ref ${cls}`, x1: m.l, x2: right, y1: y(v), y2: y(v) }),
    svg("text", { class: `ref-lbl ${cls}`, x: right + 6, y: lblY[cls] + 4 }, text)];

  const cross = svg("line", { class: "cross", y1: m.t, y2: H - m.b, visibility: "hidden" });
  const hit = svg("rect", { class: "hit", x: m.l, y: 0, width: right - m.l, height: H });
  plot.replaceChildren(svg("svg", { width: W, height: H, "aria-hidden": "true" },
    svg("rect", { class: "zone", x: m.l, y: y(deal.threshold_price), width: right - m.l,
      height: Math.max(0, H - m.b - y(deal.threshold_price)) }),
    svg("line", { class: "axis", x1: m.l, x2: right, y1: H - m.b, y2: H - m.b }),
    svg("text", { class: "tick", x: m.l, y: H - 6 }, dayMonth.format(d(h[0].date))),
    svg("text", { class: "tick", x: right, y: H - 6, "text-anchor": "end" }, "dziś"),
    ...refLine(deal.baseline_used, "avg", `${stat.nom} ${money(deal.baseline_used)}`),
    ...refLine(deal.threshold_price, "thr", `próg ${money(deal.threshold_price)}`),
    svg("path", { class: "seg", d: path(h, "segment_avg") }),
    ...runs.filter((r) => r.length > 1).map((r) => svg("path", { class: "flight", d: path(r, "price") })),
    ...runs.filter((r) => r.length === 1 && r[0] !== last)
      .map((r) => svg("circle", { class: "lone", cx: x(r[0].date), cy: y(r[0].price), r: 3 })),
    cross,
    last.price != null ? svg("circle", { class: "today", cx: x(last.date), cy: y(last.price), r: 5 }) : null,
    hit));

  const tip = el("div", { class: "tip", hidden: "" });
  plot.append(tip);
  const show = (ev) => {
    const box = plot.getBoundingClientRect();
    const px = ev.clientX - box.left;
    const p = h.reduce((a, b) => (Math.abs(x(b.date) - px) < Math.abs(x(a.date) - px) ? b : a));
    const cx = x(p.date);
    cross.setAttribute("x1", cx); cross.setAttribute("x2", cx); cross.setAttribute("visibility", "visible");
    tip.replaceChildren(
      el("b", {}, p === last ? "Dziś" : fullDate.format(d(p.date))),
      el("span", {}, `Ten lot: ${p.price == null ? "brak oferty" : money(p.price)}`),
      el("span", {}, `Średnia trasy: ${money(p.segment_avg)} (${plural(p.segment_flights, "lot", "loty", "lotów")})`));
    tip.hidden = false;
    const tw = tip.offsetWidth;
    tip.style.left = `${Math.max(0, Math.min(W - tw, cx + 12 + tw > W ? cx - 12 - tw : cx + 12))}px`;
  };
  hit.addEventListener("pointermove", show);
  hit.addEventListener("pointerdown", show);
  hit.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
}

// Regular airlines on the same route (Aviasales data). Context only: it never decides a deal.
const AVIASALES = "https://www.aviasales.com/";

function market(deal, params) {
  const m = deal.market;
  if (!m) return null;  // segment not checked recently
  const tol = params.market_stay_tolerance_days ?? 2;
  const checked = m.checked_at ? `Sprawdzono ${dayMonth.format(new Date(m.checked_at))}.` : "";
  if (m.price == null) {
    return el("p", { class: "market" },
      `Linie regularne: w danych Aviasales nie ma w tym miesiącu lotów bez przesiadek ` +
      `na podobną liczbę dni (±${days(tol)}). ${checked}`);
  }
  const when = m.same_dates ? "te same daty"
    : `${dayMonth.format(d(m.outbound_date))} – ${dayMonth.format(d(m.return_date))}`;
  const from = m.origin_airport && m.origin_airport !== deal.origin_iata
    ? `, wylot: ${m.origin_airport_name ?? m.origin_airport}` : "";
  const diff = deal.current_price - m.price;
  const cmp = Math.abs(diff) < 1 ? "Czarter kosztuje tyle samo."
    : `Czarter jest o ${money(Math.abs(diff))} ${diff > 0 ? "droższy" : "tańszy"}.`;
  const url = typeof m.url === "string" && m.url.startsWith(AVIASALES) ? m.url : AVIASALES;
  return el("p", { class: "market" },
    "Linie regularne bez przesiadek: ", el("b", {}, `od ${money(m.price)}`),
    ` (${m.airline_name}, ${when}${from}), cena bez bagażu rejestrowanego. ${cmp} `,
    "Źródło: ", el("a", { href: url, rel: "noopener nofollow", target: "_blank" }, "Aviasales"),
    m.found_date ? `, cena znaleziona ${dayMonth.format(d(m.found_date))}.` : ".");
}

// Same physical flight at other operators (same route, dates and flight number), cheapest fare each.
// Prices are compared with a checked bag: TUI adds it to the listed price (ingest/baggage.py).
const withBag = (x) => (x.current_price ?? x.price) + (x.bag_fee ?? 0);

function also(deal) {
  const others = deal.also ?? [];
  if (!others.length) return null;
  const label = (o) => {
    const info = operatorInfo(o.operator);
    const href = offerUrl(o) ?? info.url;
    const name = href ? el("a", { href, rel: "noopener", target: "_blank" }, info.name) : info.name;
    return [name, ` ${money(withBag(o))}${o.is_deal ? " (też okazja)" : ""}`];
  };
  const own = withBag(deal);
  const best = withBag(others[0]) < own ? others[0] : null;  // sorted by the same total in the export
  const rest = best ? others.slice(1) : others;
  return el("p", { class: "also" },
    best ? el("b", {}, "Ten sam lot taniej: ", label(best), ". ") : null,
    rest.length ? [`${best ? "Sprzedaje go też" : "Ten sam lot sprzedaje też"}: `,
                   rest.flatMap((o, i) => [i ? ", " : "", ...label(o)]), "."] : null,
    [deal, ...others].some((o) => o.bag_fee) ? ` Porównujemy ceny z bagażem rejestrowanym (tu: ${money(own)}).` : null);
}

// window_end is as_of - 1, so this counts days from as_of to departure.
const leadDays = (deal) => Math.round((d(deal.outbound_date) - d(deal.window_end)) / 86400000) - 1;
const LAST_MINUTE_DAYS = 14;

function lastMinute(deal) {
  const n = leadDays(deal);
  return n <= LAST_MINUTE_DAYS ? el("span", { class: "badge" }, n <= 1 ? "Last minute: wylot jutro" : `Last minute: wylot za ${days(n)}`) : null;
}

// "Podobne loty zwykle 2 100 zł": the finding in plain words; the full formula is one tap away.
function usual(deal) {
  return el("p", { class: "usual" }, `${deal.bag_fee ? "Z bagażem podobne" : "Podobne"} loty kosztują zwykle `, el("b", {}, money(deal.baseline_used)),
    deal.own_avg == null ? "." : [", a ten dotąd średnio ", el("b", {}, money(deal.own_avg)), "."]);
}

function lowestEver(deal) {
  if (deal.lowest_before == null || deal.current_price >= deal.lowest_before) return null;
  return el("span", { class: "badge low" }, `najtaniej od ${fullDate.format(d(deal.tracked_since))}, odkąd śledzimy ten lot`);
}

// What happened to earlier deals of this operator three days after we first showed them.
const MIN_OUTCOMES = 20;  // fewer flights say nothing
const share = (part, all) => `${Math.round((100 * part) / all)}%`;

function afterDeal(deal, stats) {
  const s = (stats ?? []).find((x) => x.operator === deal.operator && x.days === 3);
  if (!s || s.n < MIN_OUTCOMES) return null;
  return el("p", { class: "market" }, el("b", {}, "Ile masz czasu? "),
    `Sprawdziliśmy ${plural(s.n, "okazję", "okazje", "okazji")} ${operatorInfo(deal.operator).name} z ostatnich 60 dni. Po 3 dniach ` +
    `${share(s.gone, s.n)} zniknęło z oferty, ${share(s.dearer, s.n)} zdrożało, ${share(s.same, s.n)} kosztowało tyle samo, ` +
    `a ${share(s.cheaper, s.n)} jeszcze staniało. `, el("a", { href: "/kupic-czy-czekac" }, "Kupić teraz czy poczekać?"));
}

const leave = (deal) => (deal.leave_days == null ? "" : `, ${days(deal.leave_days)} urlopu`);

function dates(deal) {
  const out = d(deal.outbound_date);
  return deal.return_date
    ? `${dayMonth.format(out)} – ${fullDate.format(d(deal.return_date))}, ${days(deal.stay_days)}`
    : `${fullDate.format(out)}, w jedną stronę`;
}

function stripParts(deal, data) {
  const params = data.params;
  const op = operatorInfo(deal.operator);
  const direct = offerUrl(deal);
  const href = direct ?? op.url;
  const priced = proofPrices(deal);
  return [
    el("div", { class: "strip-route" },
      el("span", { "aria-hidden": "true" }, deal.origin_iata),
      el("span", { "aria-hidden": "true" }, deal.dest_iata),
      el("small", {}, op.name),
      el("small", {}, deal.flight_no ? `lot ${deal.flight_no.replaceAll("/", "/\u200b")}` : "")),  // break after "/" in "ENT7033/ENT7034"
    el("div", { class: "strip-body" },
      el("h3", {}, `${deal.origin_name} – ${deal.dest_name}`, deal.dest_country ? `, ${deal.dest_country}` : "",
        deal.deal_since === deal.as_of ? el("span", { class: "badge" }, "nowa") : null),
      el("p", { class: "when" }, dates(deal) + leave(deal), lastMinute(deal), lowestEver(deal)),
      usual(priced),
      also(deal),
      el("details", { class: "more" },
        el("summary", {}, "Dlaczego to okazja: wyliczenie i historia ceny"),
        deal.bag_fee ? el("p", { class: "proof" }, bagNote(deal)) : null,
        equation(priced, params),
        ruler(priced),
        proof(priced, params),
        historyChart(priced),
        afterDeal(deal, data.after_deal),
        market(deal, params),
        deal.route_slug ? el("p", { class: "route-link" },
          el("a", { href: `/trasy/${deal.route_slug}` }, `Wszystkie loty ${deal.origin_name} – ${deal.dest_name} i kalendarz cen`)) : null)),
    el("div", { class: "strip-price" },
      el("span", { class: "now" }, money(deal.current_price)),
      el("span", { class: "meta" },
        el("span", { class: "per" }, deal.return_date ? "za osobę, w obie strony" : "za osobę"),
        el("span", { class: "off" }, `−${pct.format(deal.discount_pct)}%`)),
      deal.bag_fee == null ? null : el("span", { class: "bag" }, deal.bag_fee
        ? `+ ${money(deal.bag_fee)} za bagaż rejestrowany: ${op.name} dolicza go przy rezerwacji` : "bagaż rejestrowany w cenie"),
      href ? el("a", { class: "cta", href, rel: "noopener", target: "_blank" },
        direct ? `Ten lot na ${op.name}` : `Szukaj na ${op.name}`) : null,
      deal.route_slug ? watchButton({ slug: deal.route_slug, name: `${deal.origin_name} – ${deal.dest_name}`,
        out: deal.outbound_date, ret: deal.return_date, op: deal.operator, price: deal.current_price }) : null,
      shareButton(deal),
      reportLink(deal))];
}

// One card per route: its best deal in full, the other dates folded into one line each. A folded
// date gets its own card content when first opened (some routes have 30 deals).
function strip(group, data) {
  const [best, ...rest] = group;
  const from = Math.min(...rest.map((x) => x.current_price));
  return el("li", { class: "strip", id: cardId(best) }, stripParts(best, data),
    rest.length ? el("details", { class: "dates" },
      el("summary", {}, `Jeszcze ${plural(rest.length, "okazja", "okazje", "okazji")} na tej trasie, ${rest.length > 1 ? "od" : "za"} ${money(from)}`),
      rest.map((x) => dateRow(x, data))) : null);
}

function dateRow(deal, data) {
  const row = el("details", { class: "date-row", id: cardId(deal) },
    el("summary", {},
      el("span", { class: "d" }, dates(deal), el("small", {}, `${operatorInfo(deal.operator).name}${leave(deal)}`)),
      el("b", {}, money(deal.current_price)),
      el("span", { class: "off" }, `−${pct.format(deal.discount_pct)}%`)));
  row.addEventListener("toggle", () => row.append(el("div", { class: "strip" }, stripParts(deal, data))), { once: true });
  return row;
}

// Deals of one route stay together; groups and the dates inside follow the chosen order.
function byRoute(rows) {
  const routes = new Map();
  for (const x of rows) {
    const k = `${x.origin_iata}-${x.dest_iata}`;
    if (!routes.has(k)) routes.set(k, []);
    routes.get(k).push(x);
  }
  return [...routes.values()];
}

// Copy (or natively share) a link that opens the page on this card.
function shareButton(deal) {
  const b = el("button", { type: "button", class: "link-btn share" }, "Udostępnij");
  b.addEventListener("click", async () => {
    const url = `${location.origin}${location.pathname}#${cardId(deal)}`;
    const title = `${deal.origin_name} – ${deal.dest_name} za ${money(deal.current_price)}`;
    try {
      if (navigator.share) await navigator.share({ title, url });
      else { await navigator.clipboard.writeText(url); b.textContent = "Skopiowano link"; }
    } catch { /* user closed the share sheet */ }
  });
  return b;
}

// A ready e-mail that says which price is meant. Hidden until there is an address (CONFIG.contactEmail).
function reportLink(deal) {
  if (!CONFIG.contactEmail) return null;
  const subject = `Zła cena: ${deal.origin_name} – ${deal.dest_name}, ${dates(deal)}`;
  const body = `Na stronie: ${money(deal.current_price)} (${operatorInfo(deal.operator).name}, ${fullDate.format(d(deal.as_of))})\n` +
    `${location.origin}${location.pathname}#${cardId(deal)}\n\nU organizatora widzę: `;
  return el("a", { class: "link-btn share", href: `mailto:${CONFIG.contactEmail}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}` }, "Zła cena?");
}

const SORTS = {
  discount: (a, b) => b.discount_pct - a.discount_pct || withBag(a) - withBag(b),
  price: (a, b) => withBag(a) - withBag(b),
  date: (a, b) => a.outbound_date.localeCompare(b.outbound_date),
  newest: (a, b) => (b.deal_since ?? b.as_of).localeCompare(a.deal_since ?? a.as_of) || b.discount_pct - a.discount_pct,
};

// Filter control -> its name in the address (?z=KTW&cena=2000) and in the visitor's browser storage.
const FILTERS = { "#origin": "z", "#country": "kraj", "#month": "miesiac", "#stay": "pobyt", "#leave": "urlop", "#max-price": "cena" };
const LEAD = "termin", SORT = "kolejnosc", STORE = "filtry";
const leadChoice = () => $("#lead input:checked").value;
const setLead = (v) => { ($(`#lead input[value="${CSS.escape(v)}"]`) ?? $("#lead input")).checked = true; };

function readFilters() {
  const out = {};
  for (const [sel, name] of Object.entries(FILTERS)) if ($(sel).value) out[name] = $(sel).value;
  if (leadChoice()) out[LEAD] = leadChoice();
  if ($("#sort").value !== "discount") out[SORT] = $("#sort").value;
  return out;
}

function applyFilters(f) {
  for (const [sel, name] of Object.entries(FILTERS)) {
    $(sel).value = f[name] ?? "";
    if ($(sel).selectedIndex === -1) $(sel).value = "";  // e.g. a remembered month that has passed
  }
  setLead(f[LEAD] ?? "");
  $("#sort").value = f[SORT] ?? "discount";
  if ($("#sort").selectedIndex === -1) $("#sort").value = "discount";
}

// An address with filters wins over the remembered ones: it is what somebody shared.
function savedFilters() {
  const q = Object.fromEntries([...new URLSearchParams(location.search)]
    .filter(([k]) => [...Object.values(FILTERS), LEAD, SORT].includes(k)));
  if (Object.keys(q).length) return q;
  return recall(STORE, {});
}

function saveFilters() {
  const f = readFilters();
  const q = new URLSearchParams(location.search);
  for (const k of [...Object.values(FILTERS), LEAD, SORT]) q.delete(k);
  for (const [k, v] of Object.entries(f)) q.set(k, v);
  history.replaceState(null, "", `${location.pathname}${String(q) && `?${q}`}`);
  remember(STORE, f);
}

function matches(x) {
  const lead = leadChoice(), soon = leadDays(x) <= LAST_MINUTE_DAYS;
  const origin = $("#origin").value, country = $("#country").value, month = $("#month").value;
  const [lo, hi] = ($("#stay").value || "0-999").split("-").map(Number);
  const max = Number($("#max-price").value) || Infinity;
  return (!origin || x.origin_iata === origin) && (!country || x.dest_country === country)
    && (!month || x.outbound_date.startsWith(month))
    && (!lead || (lead === "zaraz") === soon)
    && (!$("#leave").value || (x.leave_days != null && x.leave_days <= Number($("#leave").value)))
    && (x.stay_days == null || (x.stay_days >= lo && x.stay_days <= hi))
    && withBag(x) <= max;
}

function renderDeals(data) {
  const list = $("#list");
  const sort = $("#sort").value;
  const rows = data.deals.filter(matches);
  rows.sort(SORTS[sort]);
  const routes = byRoute(rows);
  $("#found").hidden = rows.length === data.deals.length;
  $("#found-text").textContent = rows.length
    ? `Pasujące okazje: ${num.format(rows.length)} z ${num.format(data.deals.length)}.`
    : "Żadna okazja nie pasuje do tych filtrów.";
  const pages = Math.max(1, Math.ceil(routes.length / PAGE_SIZE));
  page = Math.min(page, pages);
  list.start = (page - 1) * PAGE_SIZE + 1;
  list.replaceChildren(...routes.slice(list.start - 1, page * PAGE_SIZE).map((g) => strip(g, data)));
  renderPager(data, pages);
}

const PAGE_SIZE = 10;
let page = 1;

function renderPager(data, pages) {
  const go = (n) => () => {
    page = n;
    renderDeals(data);
    $("#deals").scrollIntoView({ behavior: "smooth" });
  };
  const btn = (label, n) => {
    const b = el("button", { type: "button", class: "page-btn" }, label);
    if (n >= 1 && n <= pages) b.addEventListener("click", go(n)); else b.disabled = true;
    return b;
  };
  const prev = btn("← Poprzednia", page - 1);
  const next = btn("Następna →", page + 1);
  const pager = $("#pager");
  pager.hidden = pages < 2;
  pager.replaceChildren(prev, el("span", { "aria-live": "polite" }, `Strona ${page} z ${pages}`), next);
}

function fillSelect(sel, pairs) {
  for (const [value, label] of pairs) $(sel).append(el("option", { value }, label));
}

function setupToolbar(data) {
  if (!data.deals.length) return;
  const byName = (a, b) => a[1].localeCompare(b[1], "pl");
  const perOrigin = (iata) => data.deals.filter((x) => x.origin_iata === iata).length;
  // Every airport with flights, so yours can be remembered also on a day without deals.
  fillSelect("#origin", data.origins.map((o) => [o.iata, `${o.name} (${perOrigin(o.iata)})`]).sort(byName));
  fillSelect("#country", [...new Set(data.deals.map((x) => x.dest_country).filter(Boolean))]
    .map((c) => [c, c]).sort(byName));
  const monthName = new Intl.DateTimeFormat("pl-PL", { month: "long", year: "numeric" });
  fillSelect("#month", [...new Set(data.deals.map((x) => x.outbound_date.slice(0, 7)))].sort()
    .map((m) => [m, monthName.format(d(`${m}-01`))]));
  const soon = data.deals.filter((x) => leadDays(x) <= LAST_MINUTE_DAYS).length;
  $("#lead-all").textContent = `(${data.deals.length})`;
  $("#lead-soon").textContent = `(${soon})`;
  $("#lead-later").textContent = `(${data.deals.length - soon})`;
  $("#toolbar").hidden = $("#lead").hidden = false;
  applyFilters(savedFilters());
  const rerender = () => { page = 1; saveFilters(); renderDeals(data); };
  for (const sel of [...Object.keys(FILTERS), "#lead", "#sort"]) $(sel).addEventListener(sel === "#max-price" ? "input" : "change", rerender);
  $("#reset").addEventListener("click", () => { applyFilters({ [SORT]: $("#sort").value }); rerender(); });
}

// A shared link (#lot-...) opens the page that holds that card, with filters cleared.
function showLinked(data) {
  const id = decodeURIComponent(location.hash.slice(1));
  if (!id.startsWith("lot-")) return;
  const routes = byRoute([...data.deals].sort(SORTS[$("#sort").value]));
  const i = routes.findIndex((g) => g.some((x) => cardId(x) === id));
  if (i < 0) {
    $("#list").before(el("p", { class: "empty" }, "Ta okazja już wygasła: lot zdrożał albo zniknął z oferty. Poniżej aktualne okazje."));
    return;
  }
  applyFilters({ [SORT]: $("#sort").value });  // shown once without filters; the remembered ones stay
  page = Math.floor(i / PAGE_SIZE) + 1;
  renderDeals(data);
  const card = document.getElementById(id);
  card?.classList.add("linked");
  const folded = card?.closest("details.dates");  // not the route's best deal: unfold its line
  if (folded) folded.open = card.open = true;
  else if (card) card.querySelector("details.more").open = true;
  card?.scrollIntoView({ block: "start" });
}

function renderZones(data) {
  const names = { short: "do 3 h lotu", medium: "3–5,5 h", long: "5,5–8 h", exotic: "ponad 8 h" };
  const parts = data.zones.map((z) => `${names[z.zone] ?? z.zone}: min. ${days(z.min_sensible_stay_days)}`);
  if (parts.length) $("#zones-text").textContent =
    `Pomijamy wyjazdy zbyt krótkie jak na odległość (${parts.join("; ")}). Takie loty nie liczą się też do porównania.`;
}

// ---------- last-minute packages (flight + hotel) that are really cheaper ----------

const nightsText = (n) => n ? plural(n, "noc", "noce", "nocy") : "1 dzień, bez noclegu";

function packageStrip(x, params) {
  const out = d(x.departure_date);
  const lead = Math.round((out - d(x.as_of)) / 86400000);
  const href = offerUrl({ offer_url: x.url });
  const operator = operatorInfo(x.operator).name;
  const [nights, ...words] = nightsText(x.nights).split(" ");
  return el("li", { class: "strip" },
    el("div", { class: "strip-route" },
      el("span", {}, nights),
      el("small", {}, words.join(" ")),
      el("small", {}, operator)),
    el("div", { class: "strip-body" },
      el("h3", {}, x.name),
      el("p", { class: "when" }, `${x.place}. Wylot ${fullDate.format(out)}`,
        el("span", { class: "badge" }, lead === 1 ? "wylot jutro" : `wylot za ${days(lead)}`)),
      el("p", { class: "when" }, [x.board, `z: ${x.airports.join(", ")}`,
        x.airports.length > 1 ? "cena może zależeć od lotniska" : ""].filter(Boolean).join(" · ")),
      el("p", { class: "proof eq" },
        el("span", { class: "ok" }, money(x.current_price)),
        ` ≤ ${num.format(1 - params.discount_threshold)} × ${money(x.own_avg)} (średnia tej oferty) = ${money(x.threshold_price)}`),
      el("p", { class: "proof" }, el("span", { class: "src" },
        `Średnia z ${plural(x.history_days, "dnia", "dni", "dni")} między ${fullDate.format(d(x.window_start))} a ${fullDate.format(d(x.window_end))}. ` +
        `Najniższa cena w tym czasie: ${money(x.own_min)}.`))),
    el("div", { class: "strip-price" },
      el("span", { class: "now" }, money(x.current_price)),
      el("span", { class: "meta" },
        el("span", { class: "per" }, "za osobę, przy 2 dorosłych"),
        el("span", { class: "off" }, `−${pct.format(x.discount_pct)}%`)),
      href ? el("a", { class: "cta", href, rel: "noopener", target: "_blank" }, `Ta oferta: ${operator}`) : null));
}

function renderLastMinute(data) {
  const lm = data.last_minute;
  if (!lm?.status.last_snapshot_date) return;  // nothing collected yet: the HTML says so
  const s = lm.status, need = data.params.min_history_days;
  const checked = `Sprawdziliśmy dziś ${plural(s.offers, "ofertę", "oferty", "ofert")} (${s.operators.map((o) => operatorInfo(o).name).join(", ")}) z wylotem w ciągu ${s.max_days} dni.`;
  $("#lm-list").replaceChildren(...lm.deals.map((x) => packageStrip(x, data.params)));
  $("#lm-status").replaceChildren(...(
    s.last_snapshot_date !== data.as_of ? [el("p", {}, `Dziś nie udało się sprawdzić tych cen. Ostatni odczyt: ${fullDate.format(d(s.last_snapshot_date))}.`)]
    : lm.deals.length ? [el("p", {}, `${checked} Prawdziwych okazji: ${lm.deals.length}.`)]
    : s.history_days < need ? [
      el("p", {}, `${checked} Okazję ogłosimy, gdy będziemy mieć ceny tej samej oferty z co najmniej ${need} poprzednich dni.`),
      progressRow("Dni historii", s.history_days, need, `${s.history_days} z ${need}`)]
    : [el("p", {}, `${checked} Żadna nie jest dziś prawdziwą okazją.`)]));
}

// Home page: the biggest drops only; the full list with the proof is on /wycieczki.
function renderPackages(data) {
  const deals = data.last_minute?.deals ?? [];
  if (!deals.length) return;
  $("#packages ul").replaceChildren(...deals.slice(0, 3).map((x) => el("li", {},
    el("h3", {}, el("a", { href: "/wycieczki" }, x.name), el("small", {}, ` ${x.place}`)),
    el("p", {}, el("b", {}, money(x.current_price)), " za osobę, ",
      el("span", { class: "down" }, `${pct.format(x.discount_pct)}% taniej niż średnia tej oferty`),
      ` · wylot ${dayMonth.format(d(x.departure_date))}, ${nightsText(x.nights)} · z: ${x.airports.join(", ")}`))));
  $("#packages-all").textContent = `Zobacz wyliczenia i linki do ofert (${deals.length})`;
  $("#packages").hidden = false;
}

// ---------- archive: deals that ended, and what happened to the price next ----------

const ARCHIVE_STEP = 20;

function outcome(a, asOf, checked) {
  if (a.outbound_date === asOf) return "Wylot dziś";
  if (a.outbound_date < asOf) return `Odleciał ${dayMonth.format(d(a.outbound_date))}`;
  if (a.last_seen !== asOf || a.last_price == null) {
    if (!checked.has(a.operator)) return "Nie wiemy: dziś nie udało się sprawdzić wszystkich cen tego biura";
    return `Zniknął z oferty po ${a.last_seen ? dayMonth.format(d(a.last_seen)) : "?"} (wyprzedany lub wycofany)`;
  }
  const diff = a.last_price - a.current_price;
  const text = `Dziś ${money(a.last_price)}`;
  if (Math.abs(diff) < 1) return `${text}, tyle samo`;
  return diff > 0 ? el("span", { class: "up" }, `${text}, drożej o ${money(diff)}`) : `${text}, taniej o ${money(-diff)}`;
}

function renderArchive(data) {
  const rows = data.archive?.deals ?? [];
  if (!rows.length) {
    $("#archive-summary").replaceChildren(el("p", {}, "Żadna okazja jeszcze się nie skończyła."));
    return;
  }
  const asOf = data.as_of;
  const flown = rows.filter((a) => a.outbound_date <= asOf).length;
  const onSale = rows.filter((a) => a.outbound_date > asOf && a.last_seen === asOf && a.last_price != null);
  // A flight we don't see is gone only if its operator was fully checked that day.
  const checked = new Set(data.status.operators.filter((o) => o.complete).map((o) => o.operator));
  const unknown = rows.filter((a) => a.outbound_date > asOf && a.last_seen !== asOf && !checked.has(a.operator)).length;
  const gone = rows.length - flown - onSale.length - unknown;
  const pricier = onSale.filter((a) => a.last_price - a.current_price >= 1).length;
  const avg = rows.reduce((s, a) => s + a.discount_pct, 0) / rows.length;
  $("#archive-summary").replaceChildren(el("p", {},
    `Z ostatnich ${data.archive.days} dni: ${plural(rows.length, "okazja", "okazje", "okazji")}, które już się skończyły, ` +
    `średnio ${pct.format(avg)}% poniżej zwykłej ceny. Już odleciało: ${flown}. Zniknęło z oferty (wyprzedane lub wycofane): ` +
    `${gone}. Nadal w sprzedaży: ${onSale.length}` + (onSale.length ? `, w tym drożej niż podczas okazji: ${pricier}.` : ".") +
    (unknown ? ` Dziś nie udało się sprawdzić: ${unknown}.` : "")));
  const tr = (a) => el("tr", {},
    el("td", {}, `${a.origin_name} – ${a.dest_name}`, el("small", {}, operatorInfo(a.operator).name)),
    el("td", {}, a.return_date ? `${dayMonth.format(d(a.outbound_date))} – ${dayMonth.format(d(a.return_date))}`
      : dayMonth.format(d(a.outbound_date)), el("small", {}, a.stay_days != null ? days(a.stay_days) : "")),
    el("td", {}, money(a.current_price), el("small", {}, `−${pct.format(a.discount_pct)}%, zwykle ${money(a.baseline_used)}`)),
    el("td", {}, a.first_day === a.last_day ? dayMonth.format(d(a.first_day))
      : `${dayMonth.format(d(a.first_day))} – ${dayMonth.format(d(a.last_day))}`),
    el("td", {}, outcome(a, asOf, checked)));
  let shown = 0;
  const more = $("#archive-more");
  const step = () => {
    $("#archive-list").append(...rows.slice(shown, shown + ARCHIVE_STEP).map(tr));
    shown += ARCHIVE_STEP;
    more.hidden = shown >= rows.length;
  };
  more.addEventListener("click", step);
  step();
  $("#archive-table").hidden = false;
}

// ---------- worked example: today's top deal, step by step ----------

function renderExample(data) {
  const top = [...data.deals].sort(SORTS.discount)[0];
  if (!top) return;
  const x = proofPrices(top);
  const p = data.params;
  const factor = num.format(1 - p.discount_threshold);
  const thr = pct.format(p.discount_threshold * 100);
  const month = new Intl.DateTimeFormat("pl-PL", { month: "long", year: "numeric" }).format(d(x.outbound_date));
  const ok = () => el("span", { class: "ok", "aria-label": "spełnione" }, "✓");
  const steps = [
    `Lot ${x.origin_name} – ${x.dest_name} (${operatorInfo(x.operator).name}), ${fullDate.format(d(x.outbound_date))}` +
      `${x.stay_days != null ? `, ${days(x.stay_days)}` : ""}. Porównujemy go z lotami tego samego biura na tej samej trasie i z tego samego miesiąca wylotu (${month}).`,
    bagNote(x),
    `Z dni ${fullDate.format(d(x.window_start))} – ${fullDate.format(d(x.window_end))} mamy ${plural(x.baseline_obs, "odczyt", "odczyty", "odczytów")} cen ` +
      `takich lotów (${plural(x.baseline_flights, "lot", "loty", "lotów")}). Najpierw liczymy średnią każdego lotu, potem ${stat.acc} z tych średnich: ${money(x.baseline_used)}.`,
    `Próg okazji: ${factor} × ${money(x.baseline_used)} = ${money(x.threshold_price)}.`,
    [`Cena dziś: ${money(x.current_price)}, czyli nie więcej niż próg `, ok(), ` (${pct.format(x.discount_pct)}% poniżej ${stat.gen}).`],
    x.own_avg == null ? null : [`Ten sam lot kosztował w tym czasie średnio ${money(x.own_avg)}; dziś jest tańszy o ` +
      `${pct.format(x.own_drop_pct)}%, czyli też co najmniej ${thr}% `, ok(), "."],
  ];
  $("#example-steps").replaceChildren(...steps.filter(Boolean).map((s) => el("li", {}, s)));
  $("#example").hidden = false;
}

function setupDonate() {
  if (!CONFIG.donateUrl || !$("#donate")) return;
  $("#donate-link").href = CONFIG.donateUrl;
  $("#donate").hidden = false;
}

function setupContact() {
  if (!CONFIG.contactEmail || !$("#kontakt")) return;
  $("#contact-link").href = `mailto:${CONFIG.contactEmail}`;
  $("#contact-link").textContent = CONFIG.contactEmail;
  $("#kontakt").hidden = false;
}

async function main() {
  setupDonate();
  setupContact();
  if ($("#watched")) showWatched($("#watched"));
  try {
    const data = await load();
    stat = STAT_WORDS[data.params.baseline_stat] ?? STAT_WORDS.avg;
    // Four pages share this file (index.html and web/pages/): each has only some of the sections.
    if ($("#wycieczki")) renderLastMinute(data);
    if ($("#archiwum")) renderArchive(data);
    if ($("#jak-liczymy")) {
      renderZones(data);
      renderExample(data);
    }
    if ($("#deals")) {
      renderStatus(data);
      setupToolbar(data);
      renderDeals(data);
      renderPackages(data);
      showLinked(data);
      $("#list").classList.add("reveal");
    }
  } catch (err) {
    const box = $("#status, #lm-status, #archive-summary, #example");
    box.hidden = false;
    box.classList.add("error");
    box.replaceChildren(
      el("h2", {}, "Nie udało się wczytać okazji"),
      el("p", {}, "Odśwież stronę za chwilę. Być może właśnie aktualizujemy dane."),
      el("p", { class: "meta" }, String(err.message || err)));
  }
}

main();
