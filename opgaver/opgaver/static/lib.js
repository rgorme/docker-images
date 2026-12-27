// Small helpers shared by the phone pages. Text always goes in as text nodes,
// never as HTML.
export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (k === "checked") el.checked = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(3).filter((k) => k != null && k !== false));
  return el;
}

const PATHS = {
  check: "M5 12.5l4.5 4.5L19.5 7",
  heart: "M12 20s-7.5-4.7-7.5-10.3A4 4 0 0 1 12 7.3a4 4 0 0 1 7.5 2.4C19.5 15.3 12 20 12 20z",
  clock: "M12 3a9 9 0 1 0 .01 0zM12 7.5V12l3 2",
  plus: "M12 5v14M5 12h14",
  back: "M15 5l-7 7 7 7",
  next: "M9 5l7 7-7 7",
  settings: "M4 7h9M19 7h1M4 17h1M11 17h9M16 5a2 2 0 1 0 .01 0zM8 15a2 2 0 1 0 .01 0z",
  day: "M12 8a4 4 0 1 0 .01 0zM12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4",
  huset: "M4 11l8-7 8 7v9H4zM10 20v-6h4v6",
  stien: "M7 21c0-5 11-4 11-9S6 8 6 3M18 12h.01",
  list: "M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01",
  week: "M4 6h16v14H4zM4 10.5h16M8 3.5V7M16 3.5V7",
  swap: "M4 8h14l-3.5-3.5M20 16H6l3.5 3.5",
  ask: "M4 5h16v11h-9l-5 4v-4H4z",
  relay: "M4 12h15M13.5 6.5L19 12l-5.5 5.5",
  flag: "M6 21V4h12l-2.5 4L18 12H6",
  morning: "M3 18h18M6.5 18a5.5 5.5 0 0 1 11 0M12 5.5V9M5 9.5l2 2M19 9.5l-2 2",
  low: "M3 8h15v8H3zM21 11v2M6 11v2",
  close: "M6 6l12 12M18 6L6 18",
  screen: "M6 3h12v18H6zM6 10h12M9 6v1.5M9 13v3",
  mad: "M5 10h14v6a3 3 0 0 1-3 3H8a3 3 0 0 1-3-3zM2.5 10h19M9.5 7c0-1.5 1-1.5 1-3M14 7c0-1.5 1-1.5 1-3",
  toej: "M8.5 4c1 2 6 2 7 0l5.5 3.5L18.5 12 17 11v9H7v-9l-1.500 1L3 7.500z",
  rent: "M5 10h14l-1.600 10.500H6.600zM5 10a7 6 0 0 1 14 0M9 14h6",
  orden: "M4 8l8-4 8 4v8.500l-8 4-8-4zM4 8l8 4 8-4M12 12v8.500",
  barn: "M12 7.500a6.300 6.300 0 1 0 .01 0zM7 8.600A2.400 2.400 0 1 1 9.600 6M14.400 6A2.400 2.400 0 1 1 17 8.600M9.800 13h.01M14.200 13h.01M10.300 16.300c1.100.9 2.300.9 3.400 0",
  dyr: "M12 12.500c-3 0-5 2.700-5 4.900 0 1.600 1.200 2.600 2.500 2.600 1 0 1.500-.5 2.500-.5s1.500.5 2.500.5c1.300 0 2.500-1 2.500-2.600 0-2.200-2-4.900-5-4.900zM5.500 9.500a1.300 1.300 0 1 0 .01 0zM9.500 5a1.300 1.300 0 1 0 .01 0zM14.500 5a1.300 1.300 0 1 0 .01 0zM18.500 9.500a1.300 1.300 0 1 0 .01 0z",
  papir: "M6 3h8.500L18 6.500V21H6zM9 11h6M9 15h6",
  ude: "M12 3l5.500 7.500H15l4 6.500H5l4-6.500H6.500zM12 17v4",
};

const SVG = "http://www.w3.org/2000/svg";
export function svg(tag, attrs, ...kids) {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  el.append(...kids);
  return el;
}
export const icon = (name) =>
  svg("svg", { viewBox: "0 0 24 24", class: "icon", "aria-hidden": "true" }, svg("path", { d: PATHS[name] }));

export class Failed extends Error {
  constructor(status, message) { super(message); this.status = status; }
}
export async function api(path, body) {
  let r;
  const stop = new AbortController(), timer = setTimeout(() => stop.abort(), 15000);
  try {
    r = await fetch("/api/" + path, body === undefined ? { signal: stop.signal } : {
      method: "POST", headers: { "content-type": "application/json", "x-opgaver": "1" }, body: JSON.stringify(body), signal: stop.signal,
    });
  } catch {
    clearTimeout(timer);
    throw new Failed(0, "Ingen forbindelse. Er telefonen på hjemmets netværk?");
  }
  let data = {};
  try { data = await r.json(); } catch { /* an error page from the way in */ }
  clearTimeout(timer);
  if (!r.ok) throw new Failed(r.status, data.error || "Noget gik galt. Prøv igen om lidt.");
  return data;
}

export const CATEGORIES = {
  mad: "Mad og indkøb", toej: "Tøj", rent: "Rengøring", orden: "Orden",
  barn: "Børn", dyr: "Dyr", papir: "Papir og aftaler", ude: "Ude og bil",
};
export const DAYPARTS = { morgen: "Morgen", formiddag: "Formiddag", eftermiddag: "Eftermiddag", aften: "Aften", altid: "Når det passer" };
export const LEVELS = { 1: "Let", 2: "Mellem", 3: "Hård" };
export const DAYS = ["mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag"];
const MONTHS = ["januar", "februar", "marts", "april", "maj", "juni", "juli", "august", "september", "oktober", "november", "december"];
export const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
export const dateText = (iso) => `${Number(iso.slice(8))}. ${MONTHS[Number(iso.slice(5, 7)) - 1]}`;
/** The date right now where the house is, as YYYY-MM-DD. */
export const dateIn = (tz) => new Intl.DateTimeFormat("sv-SE", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
export const list = (a) => (a.length < 2 ? a.join("") : a.slice(0, -1).join(", ") + " og " + a[a.length - 1]);

export function rhythmText(r, titleOf) {
  if (r.type === "weekdays") {
    const weeks = { all: "", even: " i lige uger", odd: " i ulige uger" }[r.weeks];
    if (r.days.length === 7) return "Hver dag" + weeks;
    if (r.days.join() === "0,1,2,3,4") return "Hverdage" + weeks;
    return cap(list(r.days.map((d) => DAYS[d]))) + weeks;
  }
  if (r.type === "interval") {
    const n = r.days;
    if (n % 7 === 0 && n < 60) return n === 7 ? "Cirka hver uge" : `Cirka hver ${n / 7}. uge`;
    if (n >= 28) { const m = Math.round(n / 30.4); return m === 1 ? "Cirka hver måned" : m === 12 ? "Cirka hvert år" : `Cirka hver ${m}. måned`; }
    return n === 1 ? "Hver dag" : `Cirka hver ${n}. dag`;
  }
  if (r.type === "once") return "Én gang, " + dateText(r.date);
  if (r.type === "after") return "Efter: " + titleOf(r.task);
  return "Når den er nødvendig";
}
