// Watched flights and routes: kept in this browser only, no account. Today's price comes from the
// data block of the generated route page, so nothing about the visitor is sent anywhere.

import { d, dayMonth, el, money, recall, remember } from "./lib.js";

const KEY = "obserwowane";
const id = (x) => [x.slug, x.out, x.ret, x.op].join("|");
const today = () => new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Warsaw" });
const watched = () => { const list = recall(KEY, []); return Array.isArray(list) ? list : []; };

function save(list) {
  remember(KEY, list);
  document.dispatchEvent(new Event("watched"));
}

// item: { slug, name, price } for a whole route, plus { out, ret, op } for one flight.
export function watchButton(item, label = "Obserwuj") {
  const b = el("button", { type: "button", class: "link-btn watch" });
  const on = () => watched().some((x) => id(x) === id(item));
  const draw = () => {
    b.textContent = on() ? "★ Obserwujesz" : `☆ ${label}`;
    b.setAttribute("aria-pressed", String(on()));
  };
  b.addEventListener("click", () => save(on()
    ? watched().filter((x) => id(x) !== id(item))
    : [...watched(), { ...item, since: today() }]));
  document.addEventListener("watched", draw);
  draw();
  return b;
}

const pages = new Map();
function routeData(slug) {
  if (!pages.has(slug)) {
    pages.set(slug, fetch(`/trasy/${encodeURIComponent(slug)}`).then(async (res) => {
      if (res.status === 404) return { flights: [], ops: {} };  // no flights on the route: no page
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const doc = new DOMParser().parseFromString(await res.text(), "text/html");
      return JSON.parse(doc.getElementById("route-data").textContent);
    }));
  }
  return pages.get(slug);
}

function change(item, data) {
  if (item.out && item.out <= today()) return "Ten lot już odleciał.";
  const prices = data.flights
    .filter(([out, ret, op]) => !item.out || (out === item.out && ret === item.ret && op === item.op))
    .map((f) => f[3]);
  if (!prices.length) return "Nie ma go w dzisiejszych cenach.";
  const now = Math.min(...prices), diff = now - item.price, since = dayMonth.format(d(item.since));
  const bag = item.op && data.bag?.[item.op];
  return [el("b", {}, `${item.out ? "" : "od "}${money(now)}`), bag ? ` + ${money(bag)} za bagaż` : "", ", ",
    diff < 0 ? el("span", { class: "down" }, `${money(-diff)} taniej niż ${since}`)
      : diff > 0 ? `${money(diff)} drożej niż ${since}` : `bez zmian od ${since}`];
}

function row(item) {
  const text = el("p", {}, "Sprawdzam cenę…");
  routeData(item.slug)
    .then((data) => text.replaceChildren(...[change(item, data)].flat(), item.op ? ` (${data.ops[item.op] ?? item.op})` : ""))
    .catch(() => { text.textContent = "Nie udało się sprawdzić ceny. Odśwież stronę za chwilę."; });
  const remove = el("button", { type: "button", class: "link-btn", "aria-label": `Przestań obserwować: ${item.name}` }, "Usuń");
  remove.addEventListener("click", () => save(watched().filter((x) => id(x) !== id(item))));
  return el("li", {},
    el("h3", {}, el("a", { href: `/trasy/${encodeURIComponent(item.slug)}` }, item.name),
      el("small", {}, item.out ? ` ${dayMonth.format(d(item.out))}${item.ret ? ` – ${dayMonth.format(d(item.ret))}` : ""}` : " cała trasa")),
    text, remove);
}

// Fills <section hidden><ul></ul></section> and keeps it in step with the buttons.
export function showWatched(section) {
  const draw = () => {
    const list = watched();
    section.hidden = !list.length;
    section.querySelector("ul").replaceChildren(...list.map(row));
  };
  document.addEventListener("watched", draw);
  draw();
}
