// Route page price calendar (pages from scripts/build_pages.py). Data: #route-data JSON
// {as_of, ops, flights: [[outbound, return, operator, price, is_deal, url], ...]}. textContent only.

const zl = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 0, useGrouping: "always" });
const money = (v) => `${zl.format(v)} zł`;
const monthFmt = new Intl.DateTimeFormat("pl-PL", { month: "long", year: "numeric" });
const dayFmt = new Intl.DateTimeFormat("pl-PL", { weekday: "long", day: "numeric", month: "long" });
const shortFmt = new Intl.DateTimeFormat("pl-PL", { day: "numeric", month: "short" });
const d = (iso) => new Date(`${iso}T00:00:00`);
const iso = (dt) => `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v; else node.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c != null) node.append(c);
  return node;
}

function main() {
  const data = JSON.parse(document.getElementById("route-data").textContent);
  const byDay = new Map();
  for (const [out, ret, op, price, deal, url] of data.flights) {
    if (!byDay.has(out)) byDay.set(out, []);
    byDay.get(out).push({ out, ret, op, price, deal, url });
  }
  for (const list of byDay.values()) list.sort((a, b) => a.price - b.price);

  // Colour each day by the tercile of its cheapest price on this route.
  const mins = [...byDay.values()].map((l) => l[0].price).sort((a, b) => a - b);
  const cut1 = mins[Math.floor(mins.length / 3)], cut2 = mins[Math.floor((2 * mins.length) / 3)];
  const level = (p) => (p <= cut1 ? "cheap" : p <= cut2 ? "mid" : "high");

  const months = [...new Set([...byDay.keys()].map((k) => k.slice(0, 7)))].sort();
  let mi = 0;
  const root = document.getElementById("calendar");
  const detail = el("div", { class: "cal-detail", "aria-live": "polite" });

  const showDay = (key) => {
    const list = byDay.get(key);
    detail.replaceChildren(
      el("h3", {}, `Wylot ${dayFmt.format(d(key))}`),
      el("ul", { class: "cal-flights" }, list.map((f) => {
        const name = data.ops[f.op] ?? f.op;
        const stay = f.ret ? Math.round((d(f.ret) - d(f.out)) / 86400000) : null;
        return el("li", {},
          el("span", {}, f.ret ? `powrót ${shortFmt.format(d(f.ret))}, ${stay} ${stay === 1 ? "dzień" : "dni"}` : "w jedną stronę"),
          f.url ? el("a", { href: f.url, rel: "noopener", target: "_blank" }, name) : el("span", {}, name),
          el("b", {}, money(f.price)),
          f.deal ? el("span", { class: "badge" }, "okazja") : null);
      })));
  };

  const render = () => {
    const [y, m] = months[mi].split("-").map(Number);
    const first = new Date(y, m - 1, 1);
    const lead = (first.getDay() + 6) % 7;  // Monday first
    const dim = new Date(y, m, 0).getDate();
    const cells = [];
    for (let i = 0; i < lead; i++) cells.push(el("span", { class: "cal-empty", "aria-hidden": "true" }));
    for (let day = 1; day <= dim; day++) {
      const key = iso(new Date(y, m - 1, day));
      const list = byDay.get(key);
      if (!list) { cells.push(el("span", { class: "cal-day none" }, el("span", { class: "n" }, String(day)))); continue; }
      const min = list[0].price;
      const b = el("button", { type: "button", class: `cal-day ${level(min)}${list.some((f) => f.deal) ? " deal" : ""}`,
        "aria-label": `${dayFmt.format(d(key))}: od ${money(min)}, ${list.length} lotów` },
        el("span", { class: "n" }, String(day)), el("span", { class: "p" }, zl.format(min)));
      b.addEventListener("click", () => {
        root.querySelectorAll(".cal-day.sel").forEach((x) => x.classList.remove("sel"));
        b.classList.add("sel");
        showDay(key);
      });
      cells.push(b);
    }
    const nav = (label, delta) => {
      const btn = el("button", { type: "button", class: "page-btn" }, label);
      const to = mi + delta;
      if (to < 0 || to >= months.length) btn.disabled = true;
      else btn.addEventListener("click", () => { mi = to; render(); });
      return btn;
    };
    root.replaceChildren(
      el("div", { class: "cal-head" }, nav("←", -1), el("h3", {}, monthFmt.format(first)), nav("→", 1)),
      el("div", { class: "cal-grid" },
        ["pn", "wt", "śr", "cz", "pt", "sb", "nd"].map((w) => el("span", { class: "cal-wd", "aria-hidden": "true" }, w)),
        cells),
      el("p", { class: "cal-legend" },
        el("span", { class: "sw cheap" }), "najtańsza trzecia część dni ",
        el("span", { class: "sw high" }), "najdroższa ",
        el("span", { class: "sw deal" }), "jest okazja"),
      detail);
    detail.replaceChildren();
  };
  render();
}

main();
