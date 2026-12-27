// The shared screen. Kept to older JavaScript than the phone pages, for the
// fridge's browser.
import { h, icon, api, DAYPARTS, DAYS, LEVELS, cap, dateText, dateIn } from "./lib.js";

const app = document.getElementById("app");
let state = null, sheet = null, sheetTimer = 0, offline = false, busy = false, asked = 0;

function put(...kids) {
  while (app.firstChild) app.removeChild(app.firstChild);
  app.append(...kids.filter(Boolean));
}
function close() { sheet = null; clearTimeout(sheetTimer); draw(); }
function open(what, seconds) { sheet = what; clearTimeout(sheetTimer); sheetTimer = setTimeout(close, seconds * 1000); }

/** Whether it went through. */
async function send(path, body) {
  if (busy) return false;
  busy = true;
  asked++; // an answer already on its way is older than this one
  let done = false;
  try { state = await api(path, body); offline = false; done = true; } catch (e) {
    if (e.status === 401) { state = null; pair(); return false; }
    if (e.status === 0) lost();
    else await refresh();
  } finally { busy = false; }
  draw();
  return done;
}

/** No connection. What is on the screen stays, but never into the next day. */
function lost() {
  offline = true;
  if (state && state.date !== dateIn(state.tz)) {
    state = null; sheet = null;
    put(h("div", { class: "pair" }, h("h1", null, "Opgaver"), h("p", null, "Ingen forbindelse lige nu. Skærmen prøver selv igen.")));
  }
}

async function medicine(p, action) {
  // Without an answer about this very person, nothing is shown.
  if (await send("screen/medicine", { person: p.id, action }) && state.shown && state.shown.person === p.id) { open({ person: p.id, at: state.shown.at }, action === "undo" ? 8 : 15); draw(); }
}

function med(p) {
  const m = p.medicine;
  if (!m) return null;
  if (m.state === "open") {
    return h("button", { class: "med", onclick: () => medicine(p, "mark") }, icon("morning"), h("span", null, h("b", null, "Morgen"), "Tryk, når den er taget"));
  }
  return h("button", { class: "med " + m.state, onclick: () => medicine(p, "show") }, icon(m.state === "marked" ? "check" : "morning"),
    h("span", null, h("b", null, "Morgen"), m.state === "marked" ? "Kl. " + m.at : "Tryk for at se"));
}

function task(o) {
  const done = o.status === "done";
  return h("button", { class: `task l${o.level}${done ? " done" : ""}`, "aria-pressed": String(done), onclick: () => send("screen/occurrence/" + o.id, { done: !done }) },
    h("span", null, h("b", null, o.title), h("small", null, done ? "Gjort kl. " + o.closed_at
      : [LEVELS[o.level], o.daypart !== "altid" && DAYPARTS[o.daypart].toLowerCase(), o.deadline && (o.overdue ? "fristen er gået" : "skal nås i dag")].filter(Boolean).join(" · "))),
    h("div", { class: "box" }, icon("check")));
}

function overlay() {
  if (!sheet) return null;
  const p = state.people.find((x) => x.id === sheet.person);
  return h("div", { class: "over", onclick: (e) => { if (e.target === e.currentTarget) close(); } }, h("div", { role: "dialog", "aria-label": "Morgen" },
    h("h2", null, p.name), sheet.at ? h("p", null, "Markeret i dag kl. " + sheet.at + ".") : h("p", null, "Der er ikke sat flueben i dag."),
    sheet.at ? h("button", { class: "btn quiet", onclick: () => medicine(p, "undo") }, "Fortryd fluebenet")
      : [h("p", null, "Er du i tvivl, så tjek æsken først."), h("button", { class: "btn", onclick: () => medicine(p, "mark") }, "Den er taget nu")],
    h("button", { class: "btn" + (sheet.at ? "" : " quiet"), onclick: close }, "Luk")));
}

function draw() {
  if (!state) return;
  const s = state, name = (id) => s.people.find((p) => p.id === id).name;
  put(offline && h("div", { class: "offline" }, "Ingen forbindelse lige nu. Skærmen prøver selv igen."),
    h("header", null, h("h1", null, cap(DAYS[s.weekday]) + " " + dateText(s.date)), h("p", null, `Uge ${s.week}, ${s.even ? "lige" : "ulige"}`)),
    ...s.away.map((a) => h("p", { class: "away" }, `${name(a.person)} har ${a.label} ${a.daypart === "aften" ? "i aften" : "i " + a.daypart}.`)),
    h("div", { class: "people" }, s.people.map((p) => h("section", { class: "person" }, h("h2", null, p.name), med(p),
      p.picks.map(task), !p.picks.length && h("p", { class: "empty" }, "Ikke noget særligt i dag."),
      p.also.length > 0 && h("p", { class: "also" }, "Faste ting"), p.also.map(task)))),
    s.house_done && h("div", { class: "finish" }, h("h2", null, "Huset er i orden."), h("p", null, "Resten af tiden er jeres.")),
    overlay());
}

async function refresh() {
  const mine = ++asked;
  try {
    const got = await api("screen");
    if (mine !== asked) return;
    state = got; offline = false;
  } catch (e) {
    if (e.status === 401) { state = null; return pair(); }
    lost();
  }
  draw();
}

async function pair() {
  try {
    const p = await api("screen/pair", {});
    if (p.approved) return refresh();
    put(h("div", { class: "pair" }, h("h1", null, "Tilknyt denne skærm"), h("p", null, "Åbn Opgaver på telefonen, vælg indstillinger og skriv:"),
      h("p", { class: "code" }, p.code.slice(0, 3) + " " + p.code.slice(3))));
  } catch (e) { put(h("div", { class: "pair" }, h("h1", null, "Opgaver"), h("p", null, e.message))); }
}

setInterval(() => { if (!document.hidden && !busy && !sheet) { if (state) refresh(); else pair(); } }, 15000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && state && !busy) refresh(); });
refresh();
