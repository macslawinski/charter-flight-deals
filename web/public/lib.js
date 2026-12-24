// Helpers shared by all pages: DOM building via textContent (never innerHTML) and Polish formats.

// useGrouping "always": pl-PL skips the separator for 4-digit numbers by default (1249 vs 1 249).
export const zl = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 0, useGrouping: "always" });
export const pct = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 1 });
export const num = new Intl.NumberFormat("pl-PL", { useGrouping: "always" });
export const dayMonth = new Intl.DateTimeFormat("pl-PL", { day: "numeric", month: "short" });

export const d = (iso) => new Date(`${iso}T00:00:00`);
export const money = (v) => `${zl.format(v)}\u00a0zł`;
export const days = (n) => `${n} ${n === 1 ? "dzień" : "dni"}`;

// Polish plural: plural(2, "lot", "loty", "lotów") -> "2 loty".
export const plural = (n, one, few, many) =>
  `${num.format(n)} ${n === 1 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? few : many}`;

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "style") for (const [p, val] of Object.entries(v)) node.style.setProperty(p, val);
    else node.setAttribute(k, v);
  }
  for (const c of children.flat(Infinity)) if (c != null) node.append(c);
  return node;
}

// The visitor's own choices, in this browser only. Blocked storage must never break a page.
export function recall(key, fallback) {
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
}
export function remember(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* the page still works */ }
}
