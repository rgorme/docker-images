// Small helpers. Text always goes in as text nodes, never as HTML.
export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(3).filter((k) => k != null && k !== false));
  return el;
}

const PATHS = {
  check: "M5 12.5l4.5 4.5L19.5 7",
  back: "M15 5l-7 7 7 7",
  next: "M9 5l7 7-7 7",
  close: "M6 6l12 12M18 6L6 18",
  settings: "M4 7h9M19 7h1M4 17h1M11 17h9M16 5a2 2 0 1 0 .01 0zM8 15a2 2 0 1 0 .01 0z",
  day: "M12 8a4 4 0 1 0 .01 0zM12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.400-1.400",
  mad: "M5 10h14v6a3 3 0 0 1-3 3H8a3 3 0 0 1-3-3zM2.500 10h19M9.500 7c0-1.500 1-1.500 1-3M14 7c0-1.500 1-1.500 1-3",
  kurv: "M3 9h18l-2 10H5zM8 9l3-5M16 9l-3-5",
  swap: "M4 8h14l-3.500-3.500M20 16H6l3.500 3.500",
};
export function icon(name) {
  const NS = "http://www.w3.org/2000/svg", el = document.createElementNS(NS, "svg"), path = document.createElementNS(NS, "path");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", class: "icon", "aria-hidden": "true" })) el.setAttribute(k, v);
  path.setAttribute("d", PATHS[name]);
  el.append(path);
  return el;
}

export class Failed extends Error {
  constructor(status, message) { super(message); this.status = status; }
}
export async function api(path, body) {
  const stop = new AbortController(), timer = setTimeout(() => stop.abort(), 40000);
  let r;
  try {
    r = await fetch("/api/" + path, body === undefined ? { signal: stop.signal } : {
      method: "POST", headers: { "content-type": "application/json", "x-hjemmet": "1" }, body: JSON.stringify(body), signal: stop.signal,
    });
  } catch {
    throw new Failed(0, "Ingen forbindelse. Er telefonen på hjemmets netværk?");
  } finally { clearTimeout(timer); }
  let data = {};
  try { data = await r.json(); } catch { /* an error page from the way in */ }
  if (!r.ok) throw new Failed(r.status, data.error || "Noget gik galt. Prøv igen om lidt.");
  return data;
}

export const DAYS = ["mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag"];
const MONTHS = ["januar", "februar", "marts", "april", "maj", "juni", "juli", "august", "september", "oktober", "november", "december"];
export const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
// Dates are YYYY-MM-DD and counted in UTC, so the phone's time zone never moves one.
export const weekday = (iso) => DAYS[(new Date(iso + "T00:00Z").getUTCDay() + 6) % 7];
export const dateText = (iso) => `${Number(iso.slice(8))}. ${MONTHS[Number(iso.slice(5, 7)) - 1]}`;
export const plusDays = (iso, n) => new Date(Date.parse(iso + "T00:00Z") + n * 864e5).toISOString().slice(0, 10);
export const list = (a) => (a.length < 2 ? a.join("") : a.slice(0, -1).join(", ") + " og " + a[a.length - 1]);
