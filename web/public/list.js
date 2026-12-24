// Filters, sorting and "show more" for lists rendered by scripts/extra_pages.py.
// An item is <li data-z="KTW" data-cena="1299" ...>. A control <select|input data-filter="z"> keeps
// items with the same value, data-op="max" keeps items up to the value. <select id="sort"> holds
// "attribute:asc|desc". Items sharing data-group are alternatives: only the first one is shown.

import { num, recall, remember } from "./lib.js";

const list = document.querySelector("#list");
const STEP = Number(list.dataset.step);
const items = [...list.children];
const filters = [...document.querySelectorAll("[data-filter]")];
const sort = document.querySelector("#sort");
const more = document.querySelector("#more");
let limit = STEP;

const matches = (li, f) => {
  const value = li.dataset[f.dataset.filter];
  return !f.value || (f.dataset.op === "max" ? Number(value) <= Number(f.value) : value === f.value);
};

function render() {
  const [key, dir] = sort.value.split(":");
  const sign = dir === "desc" ? -1 : 1;
  const order = (a, b) => sign * a.dataset[key].localeCompare(b.dataset[key], "en", { numeric: true });
  const groups = new Set();
  const found = items.filter((li) => filters.every((f) => matches(li, f))).sort(order).filter((li) => {
    const g = li.dataset.group;
    if (g == null) return true;
    return !groups.has(g) && groups.add(g);
  });
  const visible = found.slice(0, limit);
  for (const li of visible) li.hidden = false;
  list.replaceChildren(...visible);
  document.querySelector("#count").textContent = found.length ? `Znaleziono: ${num.format(found.length)}.` : "Nic nie pasuje do tego wyboru. Zmień jeden z filtrów.";
  more.hidden = found.length <= limit;
}

// The address (?z=KTW&m=2027-02) wins; otherwise the airport chosen anywhere on the site is remembered.
const query = new URLSearchParams(location.search);
for (const f of filters) {
  const name = f.dataset.filter;
  const value = query.get(name) ?? (name === "z" && !String(query) ? recall("filtry", {}).z : null);
  if (value) f.value = value;
  if (f.selectedIndex === -1) f.value = "";
  f.addEventListener(f.tagName === "INPUT" ? "input" : "change", () => {
    const q = new URLSearchParams(filters.filter((x) => x.value).map((x) => [x.dataset.filter, x.value]));
    history.replaceState(null, "", `${location.pathname}${String(q) && `?${q}`}`);
    if (name === "z") {
      const { z: _, ...rest } = recall("filtry", {});
      remember("filtry", f.value ? { ...rest, z: f.value } : rest);
    }
    limit = STEP;
    render();
  });
}
sort.addEventListener("change", render);
more.addEventListener("click", () => { limit += STEP; render(); });
document.querySelector("#filters").hidden = false;
render();
