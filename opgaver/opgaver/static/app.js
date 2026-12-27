import { h, svg, icon, api, CATEGORIES, DAYPARTS, LEVELS, DAYS, cap, dateText, dateIn, list, rhythmText } from "./lib.js";
import { picture } from "./pictures.js";

const app = document.getElementById("app");
const S = { me: null, people: [], settings: null, today: null };
const name = (id) => (S.people.find((p) => p.id === id) || {}).name || "";
const other = () => S.people.find((p) => p.id !== S.me) || { id: 0, name: "den anden" };

// -- messages at the bottom --------------------------------------------------
let toastTimer;
function toast(text) {
  const el = document.getElementById("toast");
  el.textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.textContent = ""; }, 5000);
}

/** Runs something from a click: one at a time and in order, with the error shown. */
let queue = Promise.resolve(), pending = 0;
function inTurn(fn) {
  pending++;
  const run = queue.then(fn).finally(() => { pending--; });
  queue = run.catch(() => {});
  return run;
}
const doing = (fn) => (e) => {
  if (e && e.type === "submit") e.preventDefault(); // now: later is too late
  const button = e && (e.submitter || e.currentTarget);
  if (button && "disabled" in button) { hold = spot(button); button.disabled = true; }
  return inTurn(async () => {
    try { await fn(e); } catch (err) {
      if (err.status === 401) return signIn();
      toast(err.message);
      if (err.status === 409 && here() === "") await load("").catch(() => {});
    } finally {
      if (button && button.isConnected) button.disabled = false;
    }
  });
};

// -- the frame ---------------------------------------------------------------
const here = () => location.hash.slice(1);
const go = (to) => { if (here() === to) load(to); else location.hash = to; };

function week(iso) { return Math.floor((Date.parse(iso) / 864e5 + 3) / 7); }
function theme() {
  const t = S.settings && S.settings.theme_weekly && S.today ? week(S.today.date) % 5 : 0;
  document.documentElement.dataset.theme = t;
  const field = getComputedStyle(document.documentElement).getPropertyValue("--field").trim();
  document.querySelector("meta[name=theme-color]").content = field;
}

function top(title, sub, { back, gear, pic } = {}) {
  return h("header", { class: "top" + (pic ? "" : " plain") }, h("div", null,
    h("div", { class: "row" },
      back != null && h("button", { class: "round", "aria-label": "Tilbage", onclick: () => go(back) }, icon("back")),
      h("div", { class: "grow" }, h("h1", { tabindex: "-1" }, title), sub && h("p", null, sub)),
      gear && h("button", { class: "round", "aria-label": "Indstillinger", onclick: () => go("indstillinger") }, icon("settings"))),
    pic));
}

function nav(active) {
  const view = S.settings.view;
  const tabs = [["", "day", "I dag"], ["vis", view === "stien" ? "stien" : "huset", view === "stien" ? "Stien" : "Huset"],
    ["opgaver", "list", "Opgaver"], ["uge", "week", "Ugen"]];
  return h("nav", { "aria-label": "Sider" }, tabs.map(([to, ic, text]) =>
    h("a", { href: "#" + to, "aria-current": to === active && "page" }, icon(ic), text)));
}

// Where the focus was, so a page drawn again does not lose it.
const spots = () => [...app.querySelectorAll("button, a, input, select, textarea")];
const label = (el) => el.getAttribute("aria-label") || el.textContent;
const spot = (el) => (app.contains(el) ? { at: spots().indexOf(el), label: label(el) } : null);
let hold = null;
function refocus(was) {
  const all = spots(), same = all[was.at];
  const el = same && label(same) === was.label ? same : all.find((x) => was.label && label(x) === was.label) || same;
  if (el) el.focus({ preventScroll: true });
}

const PAGES = ["nu", "gjort", "vis", "opgaver", "opgave", "uge", "indstillinger", "fylder"];
const isPage = (route) => PAGES.includes(route.split("/")[0]);
let shown = null;
function draw(route, ...parts) {
  // An answer that comes after the person has moved on is not shown.
  if ((route === "" || isPage(route)) && route !== (isPage(here()) ? here() : "")) return;
  const moved = shown !== route, was = spot(document.activeElement) || hold;
  hold = null;
  const y = scrollY;
  app.replaceChildren(...parts.filter(Boolean));
  if (moved) {
    scrollTo(0, 0);
    if (shown !== null) app.querySelector("h1")?.focus({ preventScroll: true });
  } else {
    scrollTo(0, y);
    if (was) refocus(was);
  }
  shown = route;
  theme();
}

const levelChip = (level, minutes) => h("span", { class: "chip l" + level }, LEVELS[level], minutes ? ` · ${minutes} min` : "");
const choice = (options, value, set, cls) => h("div", { class: "choice" }, options.map(([v, text]) =>
  h("button", { type: "button", class: cls && cls(v), "aria-pressed": String(v === value), onclick: (e) => {
    for (const b of e.currentTarget.parentNode.children) b.setAttribute("aria-pressed", String(b === e.currentTarget));
    set(v);
  } }, text)));

// -- today -------------------------------------------------------------------
const act = (o, action, body = {}) => api(`occurrence/${o.id}/${action}`, body);
async function update(promise) { S.today = await promise; if (here() === "") drawToday(); return S.today; }

function tick(o) {
  const done = o.status === "done";
  return h("button", { class: "tick", "aria-pressed": String(done), "aria-label": (done ? "Åbn igen: " : "Færdig: ") + o.title,
    onclick: doing(() => update(act(o, done ? "reopen" : "done"))) }, icon("check"));
}

const daypart = (o) => o.daypart !== "altid" && h("span", null, icon("clock"), DAYPARTS[o.daypart]);
function why(o) {
  return [
    o.deadline && h("span", null, icon("flag"), o.overdue ? "Fristen er gået" : "Skal nås i dag"),
    o.cover_for && h("span", null, icon("swap"), `Du dækker for ${name(o.cover_for)}`),
    o.next && h("span", null, icon("relay"), "Stafet: " + o.next + " kommer efter"),
  ];
}

function card(o) {
  const done = o.status === "done";
  return h("article", { class: `card task l${o.level}${done ? " done" : ""}` },
    h("button", { class: "open", onclick: () => go((done ? "gjort/" : "nu/") + o.id) },
      h("h3", null, o.title),
      !done && o.first_step && h("span", { class: "step" }, "Start med: " + o.first_step),
      h("span", { class: "meta" }, done ? doneText(o) : [h("span", null, `${LEVELS[o.level]} · ${o.minutes} min`), daypart(o), why(o)])),
    tick(o));
}

const doneText = (o) => [h("span", null, (S.today.yesterday.some((x) => x.id === o.id) ? "Gjort i går kl. " : "Gjort kl. ") + o.closed_at), h("span", { class: "change" }, "Ret tiden")];
const line = (o) => h("div", { class: "row" },
  h("button", { class: "open", onclick: () => go((o.status === "open" ? "nu/" : "gjort/") + o.id) }, h(o.status === "open" ? "b" : "span", null, o.title),
    h("span", { class: "meta" }, o.status === "open" ? [`${LEVELS[o.level]} · ${o.minutes} min`, daypart(o), why(o)] : doneText(o))), tick(o));

function morning(t) {
  if (!t.medicine.on) return null;
  const set = (marked) => doing(() => update(api("medicine", { marked })));
  if (t.medicine.at) {
    return h("div", { class: "taken" }, icon("check"), h("button", { class: "open grow", onclick: () => go("gjort/morgen") }, `Morgenmedicin markeret kl. ${t.medicine.at}`,
        h("span", { class: "meta" }, h("span", { class: "change" }, "Ret tiden"))),
      h("button", { class: "link", onclick: set(false) }, "Fortryd"));
  }
  return h("button", { class: "morning", onclick: set(true) }, icon("morning"),
    h("span", null, h("span", { class: "big" }, h("h2", null, "Morgenmedicin")), "Tryk, når du har taget den. Så kan du altid se hvornår."));
}

function othersMorning(t) {
  return Object.entries(t.medicine_others).map(([id, m]) => h("p", { class: "note" }, icon("morning"),
    m.state === "marked" ? `${name(+id)} har markeret sin morgenmedicin kl. ${m.at}.`
      : `${name(+id)} har ikke markeret sin morgenmedicin endnu.`));
}

/** At most one question at a time. */
function question(t) {
  const o = t.ask;
  if (o) {
    const say = (reason, skip) => doing(() => update(act(o, "answer", { reason, skip })));
    return h("section", { class: "card ask" }, h("h2", null, `Hvad kom i vejen for “${o.title}”?`),
      h("p", { class: "soft" }, "Det hjælper med at lægge en plan, der passer bedre."),
      h("div", { class: "choice" },
        h("button", { onclick: say("overskud") }, "Jeg havde ikke overskud"),
        h("button", { onclick: say("andet") }, "Der kom noget andet"),
        h("button", { onclick: say("uklar") }, "Uklart, hvor jeg skulle starte"),
        h("button", { onclick: say("ikke nødvendig", true) }, "Den er ikke nødvendig denne gang")),
      h("button", { class: "link", onclick: doing(() => update(act(o, "offer"))) }, `Spørg, om ${other().name} kan tage den`));
  }
  const f = t.offers[0];
  if (!f) return null;
  const reply = (yes) => doing(async () => { await update(api("offer/" + f.id, { yes })); if (yes) toast(f.occurrence_id ? "Tak. Den står på din liste." : "Aftalt."); });
  return h("section", { class: "card ask" },
    h("h2", null, f.occurrence_id ? `Kan du tage “${f.title}” i dag?` : f.turns ? `Skal I skiftes til “${f.title}”?` : `Vil du have “${f.title}” fast?`),
    h("div", { class: "meta" }, `${name(f.from_id)} spørger.`, f.level && levelChip(f.level, f.minutes)),
    h("div", { class: "row" }, h("button", { class: "btn grow", onclick: reply(true) }, "Ja, den tager jeg"),
      h("button", { class: "btn quiet grow", onclick: reply(false) }, f.occurrence_id ? "Ikke i dag" : "Nej tak")));
}

function awayNotes(t) {
  return t.away.map((a) => h("p", { class: "note" }, icon("week"),
    `${a.person === S.me ? "Du" : name(a.person)} har ${a.label} ${a.daypart === "aften" ? "i aften" : "i " + a.daypart}.`));
}

const doneRows = (rows) => h("div", { class: "lines" }, rows.map((o) => h("div", { class: "row" },
    h("button", { class: "open", onclick: () => go("gjort/" + o.id) }, h("b", null, o.title),
      h("span", { class: "meta" }, h("span", null, `${o.closed_by === S.me ? "Dig" : name(o.closed_by)}, kl. ${o.closed_at}`), h("span", { class: "change" }, "Ret tiden"))),
    o.closed_by !== S.me
      ? h("button", { class: "heart row", "aria-pressed": String(o.thanked), disabled: o.thanked,
        onclick: doing(async () => { await update(act(o, "thanks")); toast(`${name(o.closed_by)} får dit tak.`); }) }, icon("heart"), o.thanked ? "Takket" : "Sig tak")
      : o.thanked && h("span", { class: "heart row", "aria-pressed": "true" }, icon("heart"), `Tak fra ${other().name}`))));

function doneToday(t) {
  return [t.done.length > 0 && h("section", null, h("h2", null, "Gjort i dag"), doneRows(t.done)),
    t.yesterday.length > 0 && h("details", null, h("summary", null, `Gjort i går (${t.yesterday.length})`), h("section", null, doneRows(t.yesterday)))];
}

/** When something was really done. It starts as the moment of the tick. */
function drawDone(id) {
  const m = id === "morgen" && S.today.medicine.at && { title: "Morgenmedicin", closed_at: S.today.medicine.at };
  const o = m || [...S.today.done, ...S.today.yesterday].find((x) => x.id === id);
  if (!o) return go("");
  const v = { yesterday: !m && !S.today.done.includes(o), at: o.closed_at.replace(".", ":") };
  draw("gjort/" + id, top(o.title, m ? "Hvornår tog du den i dag?" : "Hvornår blev den gjort?", { back: "" }), h("main", null,
    h("form", { onsubmit: doing(async () => {
      S.today = await (m ? api("medicine", { at: v.at }) : act(o, "time", v)); go("");
      toast(`${m ? "Markeret" : "Gjort"} ${v.yesterday ? "i går " : ""}kl. ${v.at.replace(":", ".")}.`);
    }) },
      !m && choice([[false, "I dag"], [true, "I går"]], v.yesterday, (x) => { v.yesterday = x; }),
      h("label", null, "Klokken", h("input", { type: "time", required: true, value: v.at, oninput: (e) => { v.at = e.target.value; } })),
      h("button", { class: "btn wide", type: "submit" }, "Gem"))));
}

function drawToday() {
  const t = S.today, d = t.mine, hour = +t.time.slice(0, 2);
  const hello = hour < 10 ? "Godmorgen" : hour < 18 ? "Hej" : "Godaften";
  const left = d.picks.filter((o) => o.status === "open").length;
  const o = t.others[other().id];
  draw("",
    top(`${hello}, ${name(S.me)}`, `${cap(DAYS[t.weekday])} ${dateText(t.date)} · uge ${t.week}, ${t.even ? "lige" : "ulige"}`,
      { gear: true, pic: picture(t.date, S.settings.picture_daily) }),
    h("main", null,
      (t.medicine.on || Object.keys(t.medicine_others).length > 0 || t.away.length > 0) &&
        h("section", null, morning(t), othersMorning(t), awayNotes(t)),
      question(t),
      h("section", null,
        h("div", { class: "row between" }, h("h2", null, d.low ? "De lette i dag" : d.picks.length === 3 ? "Dagens tre" : "Din dag"),
          d.picks.length > 0 && h("span", { class: "soft" }, left ? `${d.picks.length - left} af ${d.picks.length} gjort` : "Alle gjort")),
        d.picks.map(card),
        !d.picks.length && h("p", { class: "card" }, "Der er ikke noget særligt på din liste i dag."),
        d.picks.length > 0 && !left && h("div", { class: "finish" },
          h("h2", null, t.house_done ? "Huset er i orden." : !d.also_done ? "Det vigtigste er gjort." : "Du er færdig for i dag."),
          h("p", null, t.house_done ? "I har begge nået det hele. Resten af tiden er jeres." : !d.also_done ? "Kun de faste ting er tilbage." : "Du må gerne stoppe her.")),
        h("div", { class: "row wrap" },
          left > 0 && h("button", { class: "btn quiet", onclick: doing(() => update(api("today/low", { low: !d.low }))) }, icon("low"),
            d.low ? "Jeg har mere overskud" : "Lav energi i dag"),
          !left && d.more && h("button", { class: "btn quiet", onclick: doing(() => update(api("today/more", {}))) }, icon("plus"), "Tag én mere"))),
      d.also.length > 0 && h("section", null, h("h2", null, "Faste ting i dag"), h("div", { class: "lines" }, d.also.map(line))),
      t.asked.length > 0 && h("p", { class: "note" }, icon("ask"), `Du har spurgt ${other().name} om: ${list(t.asked)}.`),
      o && h("section", null, h("h2", null, `${other().name} i dag`),
        h("div", { class: "lines" }, [...o.picks, ...o.also].map((x) => h("div", { class: "row" },
          h("span", { class: "grow" + (x.status === "done" ? " soft" : "") }, x.title),
          x.status === "done" ? icon("check") : h("button", { class: "link", onclick: doing(async () => { await update(act(x, "take")); toast("Den står på din liste nu."); }) }, "Jeg tager den"))),
          !o.picks.length && !o.also.length && h("div", { class: "soft" }, "Ikke noget på listen."))),
      doneToday(t)),
    nav(""));
}

// -- one task at a time ------------------------------------------------------
const findOcc = (id) => [...S.today.mine.picks, ...S.today.mine.also].find((o) => o.id === id && o.status === "open");
let clock;
const timerOf = (id) => { try { const t = JSON.parse(localStorage.timer || "null"); return t && t.id === id ? t : null; } catch { return null; } };

function timer(o) {
  const box = h("section", { class: "timer" });
  clearInterval(clock);
  const paint = () => {
    const t = timerOf(o.id);
    if (!box.isConnected && t && box.childNodes.length) return clearInterval(clock);
    if (!t) {
      box.replaceChildren(h("p", { class: "label" }, "Vil du have et ur på?"), h("div", { class: "choice" }, [5, 10, 15, 25].map((m) =>
        h("button", { onclick: () => {
          localStorage.timer = JSON.stringify({ id: o.id, end: Date.now() + m * 6e4, total: m * 6e4 });
          act(o, "start").catch(() => {});
          paint(); clock = setInterval(paint, 1000);
        } }, m + " min"))));
      return;
    }
    const left = Math.max(0, t.end - Date.now()), s = Math.ceil(left / 1000), c = 2 * Math.PI * 92;
    const stop = () => { delete localStorage.timer; clearInterval(clock); paint(); };
    if (!left) {
      if (!t.rung) { t.rung = true; localStorage.timer = JSON.stringify(t); navigator.vibrate?.([200, 100, 200]); }
      clearInterval(clock);
      box.replaceChildren(h("h2", { role: "status" }, "Tiden er gået."), h("p", null, "Du kan stoppe her eller tage en runde til."),
        h("button", { class: "btn quiet", onclick: stop }, "Nyt ur"));
      return;
    }
    box.replaceChildren(svg("svg", { viewBox: "0 0 220 220", class: "ring", role: "timer" },
      svg("circle", { class: "back", cx: 110, cy: 110, r: 92 }),
      svg("circle", { class: "run", cx: 110, cy: 110, r: 92, "stroke-dasharray": c, "stroke-dashoffset": c * (1 - left / t.total) }),
      svg("text", { x: 110, y: 112 }, `${Math.floor(s / 60)}.${String(s % 60).padStart(2, "0")}`)),
      h("button", { class: "link", onclick: stop }, "Stop uret"));
  };
  paint();
  if (timerOf(o.id)) clock = setInterval(paint, 1000);
  return box;
}

function drawFocus(id) {
  const o = findOcc(id);
  if (!o) return go("");
  const leave = (action, body, text) => doing(async () => { S.today = await act(o, action, body); go(""); if (text) toast(text); });
  const picked = S.today.mine.picks.some((x) => x.id === id);
  draw("nu/" + id, top(o.title, `${LEVELS[o.level]} for dig · ${o.minutes} min`, { back: "" }),
    h("main", { class: "focus" },
      o.first_step && h("section", null, h("p", { class: "label" }, "Start med"), h("p", { class: "big first" }, o.first_step)),
      o.steps.length > 0 && h("section", null, h("p", { class: "label" }, "Ét skridt ad gangen"), h("div", { class: "lines" },
        o.steps.map((s, i) => h("div", { class: "row" }, h("span", { class: "grow" + (s.done ? " soft" : "") }, s.text),
          h("button", { class: "tick", "aria-pressed": String(s.done), "aria-label": s.text, onclick: doing(async () => {
            S.today = await act(o, "step", { index: i, done: !s.done }); drawFocus(id);
          }) }, icon("check")))))),
      timer(o),
      o.done_when && h("section", null, h("p", { class: "label" }, "Godt nok er"), h("p", null, o.done_when)),
      o.next && h("p", { class: "note" }, icon("relay"), `Bagefter kommer “${o.next}”. Den behøver ikke være dig.`),
      h("button", { class: "btn wide", onclick: leave("done", {}, "Godt gået.") }, icon("check"), "Færdig"),
      h("section", null, h("p", { class: "label" }, "Passer den ikke lige nu?"), h("div", { class: "choice" },
        h("button", { onclick: leave("offer", {}, `${other().name} bliver spurgt.`) }, `Spørg ${other().name}`),
        !o.deadline && h("button", { onclick: leave("later", { days: 1 }, "Den kommer igen i morgen.") }, "I morgen"),
        picked && S.today.mine.more && h("button", { onclick: leave("swap") }, "Byt til en anden"),
        h("button", { onclick: leave("skip", {}, "Den springes over denne gang.") }, "Ikke nødvendig denne gang")),
      h("button", { class: "link", onclick: () => go("opgave/" + o.task_id) }, "Ret opgaven"))));
}

// -- the house and the path --------------------------------------------------
const MISSIONS = [
  "Tag én opgave, som den anden plejer at tage.", "Sig tak for tre ting, I ellers tager for givet.",
  "Find én opgave, I helt kan holde op med.", "Skriv et bedre første skridt på en af de hårde opgaver.",
  "Tag en gul opgave, før klokken er ti.", "Lav en opgave sammen med musik på.",
  "Lad én ting være godt nok, og stop der.", "Bed om hjælp til én opgave.",
];
const weekKey = (t) => String(week(t.date));

function house(rooms) {
  return h("div", { class: "house" }, h("div", { class: "roof" }, "Lyset er tændt, hvor der er i orden"),
    h("div", { class: "rooms" }, rooms.map((r) => h("button", { class: "room" + (r.open ? "" : " lit"), onclick: () => { filter.category = r.category; go("opgaver"); } },
      icon(r.category), h("span", null, h("b", null, CATEGORIES[r.category]), r.open ? (r.open === 1 ? "1 ting venter" : `${r.open} ting venter`) : "I orden")))));
}

function pathView(days) {
  const at = [[45, 300], [125, 262], [215, 280], [305, 236], [250, 160], [150, 136], [190, 52]];
  const way = "M45 300C75 262 95 262 125 262S185 282 215 280S310 280 305 236S290 170 250 160S165 176 150 136S150 70 190 52";
  return svg("svg", { viewBox: "0 0 350 345", class: "path", role: "img", "aria-label": days.map((d, i) => `${DAYS[i]}: ${d.done} gjort`).join(", ") },
    svg("path", { class: "way", d: way }), ...days.flatMap((d, i) => [
      svg("circle", { class: "stop" + (d.done ? " has" : "") + (d.today ? " now" : ""), cx: at[i][0], cy: at[i][1], r: d.today ? 25 : 20 }),
      svg("text", { x: at[i][0], y: at[i][1] + 6 }, d.done || ""), svg("text", { x: at[i][0], y: at[i][1] + 45 }, DAYS[i].slice(0, 3))]));
}

async function drawView() {
  const v = await api("view");
  const stien = S.settings.view === "stien";
  const m = MISSIONS[week(v.date) % MISSIONS.length], did = S.settings.mission_done === weekKey(v);
  draw("vis", top(stien ? "Stien" : "Huset", stien ? `Det, I har nået sammen i uge ${v.week}` : "Tryk på et rum for at se, hvad der hører til", { gear: true }),
    h("main", null, stien ? pathView(v.path) : house(v.rooms),
      S.settings.mission && h("section", { class: "card" }, h("p", { class: "label" }, "Ugens mission"), h("h2", null, m),
        h("div", { class: "row" }, h("span", { class: "grow soft" }, did ? "Klaret." : "Kun hvis du har lyst."),
          h("button", { class: "tick", "aria-label": "Mission klaret", "aria-pressed": String(did), onclick: doing(async () => {
            S.settings = (await api("settings", { settings: { mission_done: did ? "" : weekKey(v) } })).settings; await drawView();
          }) }, icon("check"))))), nav("vis"));
}

// -- all tasks ---------------------------------------------------------------
const filter = { text: "", daypart: "", level: "", category: "", owner: "" };
let T = { tasks: [], asked: [] };
const titleOf = (id) => (T.tasks.find((t) => t.id === id) || { title: "en opgave, der er væk" }).title;
const ownerText = (t) => (t.owner_id == null ? "På skift" : t.owner_id === S.me ? "Dig" : name(t.owner_id));
const both = (t) => S.people.map((p) => {
  const e = t.effort[p.id];
  return h("span", { class: "chip " + (e ? "l" + e[0] : "none") }, p.name, e ? `: ${LEVELS[e[0]].toLowerCase()}, ${e[1]} min` : ": ikke valgt");
});

function rows() {
  const q = filter.text.toLowerCase();
  const found = T.tasks.filter((t) => (!q || (t.title + " " + t.tags.join(" ")).toLowerCase().includes(q))
    && (!filter.daypart || t.daypart === filter.daypart) && (!filter.category || t.category === filter.category)
    && (!filter.level || (t.effort[S.me] || [0])[0] === +filter.level)
    && (!filter.owner || String(t.owner_id) === filter.owner));
  return [h("p", { class: "soft", role: "status" }, found.length === 1 ? "1 opgave" : `${found.length} opgaver`),
    found.length > 0 && h("div", { class: "lines" }, found.map((t) => h("div", { class: "row" },
      h("button", { class: "open", onclick: () => go("opgave/" + t.id) }, h("b", null, t.title),
        h("span", { class: "meta" }, `${ownerText(t)} · ${rhythmText(t.rhythm, titleOf)}`), h("span", { class: "meta" }, both(t))),
      h("button", { class: "round", "aria-label": `Tag “${t.title}” i dag`, onclick: doing(async () => {
        S.today = await api(`tasks/${t.id}/today`, {}); toast(`“${t.title}” står på din liste i dag.`);
      }) }, icon("plus")))))];
}

async function drawTasks() {
  T = await api("tasks");
  const out = h("section");
  const refresh = () => out.replaceChildren(...rows().filter(Boolean));
  const pick = (key, label, options) => h("select", { "aria-label": label, onchange: (e) => { filter[key] = e.target.value; refresh(); } },
    h("option", { value: "" }, label), options.map(([v, text]) => h("option", { value: v, selected: String(v) === filter[key] }, text)));
  refresh();
  draw("opgaver", top("Opgaver", "Alt, der hører til huset og familien", { gear: true }), h("main", null,
    h("button", { class: "btn wide", onclick: () => go("opgave/ny") }, icon("plus"), "Ny opgave"),
    h("div", { class: "filters" },
      h("input", { type: "search", placeholder: "Søg i navne og mærker", "aria-label": "Søg", value: filter.text, oninput: (e) => { filter.text = e.target.value; refresh(); } }),
      pick("daypart", "Alle tidspunkter", Object.entries(DAYPARTS)),
      pick("level", "Al slags energi", [[1, "Let for mig"], [2, "Mellem for mig"], [3, "Hård for mig"]]),
      pick("category", "Alle rum", Object.entries(CATEGORIES)),
      pick("owner", "Alle personer", [...S.people.map((p) => [p.id, p.name]), ["null", "På skift"]])), out), nav("opgaver"));
}

function rhythmFields(r, taskId) {
  const box = h("div", { class: "card" });
  const paint = () => {
    let detail = null;
    if (r.type === "weekdays") {
      detail = [h("div", { class: "choice" }, DAYS.map((d, i) => h("button", { type: "button", "aria-pressed": String(r.days.includes(i)), "aria-label": d, onclick: () => {
        r.days = r.days.includes(i) ? r.days.filter((x) => x !== i) : [...r.days, i].sort(); paint();
      } }, cap(d.slice(0, 3))))), choice([["all", "Hver uge"], ["even", "Lige uger"], ["odd", "Ulige uger"]], r.weeks, (v) => { r.weeks = v; })];
    } else if (r.type === "interval") {
      detail = h("label", null, "Dage, fra den sidst blev gjort", h("input", { type: "number", min: 1, max: 730, inputmode: "numeric", value: r.days, oninput: (e) => { r.days = +e.target.value; } }));
    } else if (r.type === "once") {
      detail = h("label", null, "Dato", h("input", { type: "date", value: r.date, oninput: (e) => { r.date = e.target.value; } }));
    } else if (r.type === "after") {
      detail = h("label", null, "Kommer efter", h("select", { onchange: (e) => { r.task = +e.target.value; } },
        T.tasks.filter((t) => t.id !== taskId).map((t) => h("option", { value: t.id, selected: t.id === r.task }, t.title))));
    }
    box.replaceChildren(h("label", null, "Hvor ofte", h("select", { onchange: (e) => {
      for (const k of Object.keys(r)) delete r[k];
      const first = T.tasks.find((t) => t.id !== taskId);
      Object.assign(r, { weekdays: { type: "weekdays", days: [], weeks: "all" }, interval: { type: "interval", days: 7 },
        once: { type: "once", date: S.today.date }, after: { type: "after", task: first && first.id }, need: { type: "need" } }[e.target.value]);
      paint();
    } }, [["interval", "Med nogle dages mellemrum"], ["weekdays", "Bestemte ugedage"], ["after", "Efter en anden opgave (stafet)"], ["once", "Kun én gang"], ["need", "Når den er nødvendig"]]
      .map(([v, text]) => h("option", { value: v, selected: v === r.type }, text)))), ...[detail].flat().filter(Boolean));
  };
  paint();
  return box;
}

async function drawTask(id) {
  if (!T.tasks.length || id) T = await api("tasks");
  const old = id ? T.tasks.find((t) => t.id === id) : null;
  if (id && !old) return go("opgaver");
  const mine = (old && old.effort[S.me]) || [2, 15];
  const t = old ? { ...old, rhythm: { ...old.rhythm } } : { title: "", category: "orden", daypart: "altid", tags: [], steps: [], first_step: "", done_when: "", deadline: false, rhythm: { type: "interval", days: 7 } };
  const e = { level: mine[0], minutes: mine[1] };
  const long = (key, label, hint) => h("label", null, label, h("textarea", { class: "two", maxlength: 200, value: t[key], placeholder: hint, oninput: (ev) => { t[key] = ev.target.value; } }));
  const field = (key, label, hint) => h("label", null, label, h("input", { type: "text", maxlength: 200, value: t[key], placeholder: hint, oninput: (ev) => { t[key] = ev.target.value; } }));
  const save = doing(async () => {
    T = await api(id ? "tasks/" + id : "tasks", { ...t, ...e });
    toast("Gemt."); S.today = null; go("opgaver");
  });
  const owner = (to) => doing(async () => {
    const r = await api(`tasks/${id}/owner`, { owner: to });
    toast(r.result === "asked" ? `${other().name} bliver spurgt først.` : "Ændret."); S.today = null; await drawTask(id);
  });
  draw("opgave/" + (id || "ny"), top(id ? "Ret opgave" : "Ny opgave", null, { back: "opgaver" }), h("main", null,
    old && h("section", { class: "card" }, h("p", { class: "label" }, "Hvem har den"),
      h("div", { class: "choice" }, [[S.me, "Dig"], [other().id, other().name], [null, "På skift"]].map(([v, text]) =>
        h("button", { "aria-pressed": String(v === old.owner_id), onclick: v === old.owner_id ? null : owner(v) }, text))),
      h("p", { class: "soft" }, T.asked.includes(id) ? `Venter på svar fra den, der er spurgt.` : `Du kan altid tage den. ${other().name} bliver spurgt, før opgaven skifter til ${other().name}.`)),
    h("form", { onsubmit: save },
      h("section", null, field("title", "Hvad hedder den?", ""),
        h("fieldset", null, h("legend", null, "Din farve"), choice([[1, "Let"], [2, "Mellem"], [3, "Hård"]], e.level, (v) => { e.level = v; }, (v) => "l" + v)),
        h("label", null, "Minutter for dig", h("input", { type: "number", min: 1, max: 600, inputmode: "numeric", value: e.minutes, oninput: (ev) => { e.minutes = +ev.target.value; } })),
        old && h("p", { class: "soft" }, `${other().name}: ` + (old.effort[other().id] ? `${LEVELS[old.effort[other().id][0]].toLowerCase()}, ${old.effort[other().id][1]} min. Den kan kun ${other().name} ændre.` : "har ikke valgt farve endnu.")),
        rhythmFields(t.rhythm, id)),
      // A new task only needs the few above. The rest can wait.
      h("details", { open: Boolean(id) }, h("summary", null, "Flere detaljer"), h("section", null,
        long("first_step", "Første lille skridt", "Fx: Tag kurven med ned"),
        h("label", null, "Hvornår på dagen", h("select", { onchange: (ev) => { t.daypart = ev.target.value; } }, Object.entries(DAYPARTS).map(([v, text]) => h("option", { value: v, selected: v === t.daypart }, text)))),
        h("label", null, "Rum", h("select", { onchange: (ev) => { t.category = ev.target.value; } }, Object.entries(CATEGORIES).map(([v, text]) => h("option", { value: v, selected: v === t.category }, text)))),
        h("label", { class: "switch" }, h("input", { type: "checkbox", checked: t.deadline, onchange: (ev) => { t.deadline = ev.target.checked; } }), "Den har en rigtig frist"),
        long("done_when", "Hvornår er den godt nok?", "Fx: Når tøjet ligger på plads"),
        h("label", null, "Små skridt, ét pr. linje", h("textarea", { value: t.steps.join("\n"), oninput: (ev) => { t.steps = ev.target.value.split("\n"); } })),
        h("label", null, "Mærker, adskilt af komma", h("input", { type: "text", value: t.tags.join(", "), oninput: (ev) => { t.tags = ev.target.value.split(","); } })))),
      h("button", { class: "btn wide", type: "submit" }, "Gem")),
    old && h("button", { class: "link", onclick: doing(async () => {
      if (!confirm(`Skal “${old.title}” væk fra listen?`)) return;
      T = await api(`tasks/${id}/archive`, {}); S.today = null; toast("Opgaven er væk fra listen."); go("opgaver");
    }) }, "Fjern opgaven")));
}

// -- the week ----------------------------------------------------------------
async function drawWeek(w) {
  w = w || await api("week");
  T.tasks = w.tasks;
  const by = (id) => w.tasks.find((t) => t.id === id);
  const settle = (id, owner, text) => doing(async () => { await api(`tasks/${id}/owner`, { owner, together: true }); S.today = null; if (text) toast(text); await drawWeek(); });
  const carried = (id) => w.always[id].reduce((sum, a) => sum + a.points, 0);
  const max = Math.max(1, ...S.people.map((p) => w.load[p.id].points + carried(p.id)));
  const saveReview = (extra) => api("week", { discussions: w.review.discussions, note: w.review.note, ...extra });
  const done = S.people.map((p) => w.done[p.id].count), total = done.reduce((a, b) => a + b, 0);
  const undecided = w.undecided.map(by).slice(0, 3);
  draw("uge", top("Ugens kig", `Uge ${w.week}. Tag det sammen, fx søndag.`, { gear: true }), h("main", null,
    w.pause && h("section", { class: "card ask" }, h("h2", null, "Skal vi justere?"),
      h("p", null, "Det er over en uge siden, I begge brugte Opgaver. Det siger noget om appen, ikke om jer. Skriv nederst, hvad der ikke virkede, og ret én ting.")),
    h("section", null, h("h2", null, "Det nåede I"),
      h("p", { class: "card" }, total ? `${total} ting i denne uge: ${S.people.map((p, i) => `${p.name} ${done[i]}`).join(" og ")}.` : "Der er ikke sat flueben i denne uge endnu.")),
    h("section", { class: "card" }, h("h2", null, "Har I diskuteret hverdagens gøremål i denne uge?"),
      choice([[0, "Nej"], [1, "Lidt"], [2, "Ja"]], w.review.discussions, (v) => { w.review.discussions = v; doing(async () => drawWeek(await saveReview({})))(); }),
      h("div", { class: "dots" }, w.history.map((x) => h("span", null, h("i", { class: x.discussions == null ? "" : "d" + x.discussions }), "uge " + x.week,
        h("span", { class: "vh" }, { 0: "nej", 1: "lidt", 2: "ja" }[x.discussions] || "ikke besvaret"))))),
    undecided.length > 0 && h("section", null, h("h2", null, "Aftal, hvem der har dem"),
      h("p", { class: "soft" }, `${w.undecided.length} ${w.undecided.length === 1 ? "opgave" : "opgaver"} mangler en fast aftale. Tag højst tre ad gangen.`),
      undecided.map((t) => h("div", { class: "card" }, h("h3", null, t.title), h("div", { class: "meta" }, both(t)),
        h("div", { class: "choice" }, S.people.map((p) => h("button", { onclick: settle(t.id, p.id, "Aftalt.") }, p.name)), h("button", { onclick: settle(t.id, null, "Aftalt.") }, "Vi skiftes"))))),
    h("section", null, h("h2", null, "En almindelig uge"), h("p", { class: "soft" }, "Point efter jeres egne farver: let er 1, mellem er 2 og hård er 3. Det, der fylder hver dag, tæller som en daglig opgave, og fire timers arbejde tæller som én opgave."),
      h("div", { class: "card bars" }, S.people.map((p) => {
        const l = w.load[p.id], fill = h("i"); fill.style.width = `${(100 * l.points) / max}%`;
        const hours = l.minutes / 60;
        const more = h("i", { class: "more" }), extra = carried(p.id);
        more.style.width = `${(100 * extra) / max}%`;
        return h("div", null, h("div", { class: "row between" }, h("b", null, p.name), `${Math.round(l.points + extra)} point`), h("div", { class: "bar" }, fill, more),
          h("p", { class: "soft" }, `Opgaver: ${Math.round(l.points)} point, ca. ${hours < 1 ? Math.round(l.minutes) + " min" : decimal(hours.toFixed(1)) + " timer"}`),
          w.always[p.id].length > 0 && h("p", { class: "soft" }, "Fylder altid: " + w.always[p.id].map((a) => `${a.label || "noget privat"} ${Math.round(a.points)}`).join(", ")));
      }), h("p", { class: "key" }, h("i"), "Opgaver", h("i", { class: "more" }), "Det, der altid fylder")),
      h("button", { class: "link", onclick: () => go("fylder/ny") }, "Tilføj noget, der altid fylder for dig"),
      w.suggestions.length > 0 && h("p", { class: "soft" }, "Vil I have det mere lige, kan I flytte en af de her:"),
      w.suggestions.map((s) => h("div", { class: "card" }, h("h3", null, by(s.task_id).title), h("div", { class: "meta" }, both(by(s.task_id))),
        h("button", { class: "btn quiet", onclick: settle(s.task_id, s.to, "Aftalt.") }, icon("swap"), `Flyt til ${name(s.to)}`)))),
    h("section", null, h("h2", null, `Uge ${w.ahead.week} er en ${w.ahead.even ? "lige" : "ulige"} uge`),
      w.ahead.away.length ? w.ahead.away.map((a) => h("p", { class: "note" }, icon("week"), `${cap(DAYS[(new Date(a.day).getUTCDay() + 6) % 7])}: ${name(a.person)} har ${a.label} (${a.daypart}).`))
        : h("p", { class: "note" }, icon("week"), "Ingen faste aftaler.")),
    h("section", null, h("label", null, "Hvad virkede ikke? Hvad skal vi ændre?", h("textarea", { value: w.review.note, onchange: (e) => { w.review.note = e.target.value; doing(async () => { await saveReview({}); toast("Gemt."); })(); } })))),
    nav("uge"));
}

// -- what one always carries -------------------------------------------------
const decimal = (x) => String(x).replace(".", ",");
const alwaysText = (a) => `${LEVELS[a.level]} · ${a.hours == null ? "hver dag" : decimal(a.hours) + " timer om ugen"} · ${Math.round(a.points)} point`;

async function drawAlways(id) {
  const old = id ? (await api("always")).always.find((a) => a.id === id) : null;
  if (id && !old) return go("indstillinger");
  const a = old ? { ...old } : { label: "", level: 2, hours: 37, shared: true };
  const box = h("div", { class: "card" });
  let hours = a.hours || 37;
  const paint = () => box.replaceChildren(
    h("p", { class: "label" }, "Hvordan fylder det?"),
    choice([[true, "Et antal timer om ugen"], [false, "Lidt hver dag, hele tiden"]], a.hours != null, (timed) => { a.hours = timed ? hours : null; if (!old) a.shared = timed; paint(); }),
    a.hours != null ? h("label", null, "Timer om ugen", h("input", { type: "number", min: 0.5, max: 100, step: 0.5, inputmode: "decimal", value: a.hours, oninput: (e) => { hours = a.hours = +e.target.value; } }))
      : h("p", { class: "soft" }, "Fx noget, du skal huske, holde øje med eller tage hensyn til hver dag."),
    h("label", { class: "switch" }, h("input", { type: "checkbox", checked: a.shared, onchange: (e) => { a.shared = e.target.checked; } }), `${other().name} må se navnet`),
    h("p", { class: "soft" }, `Uden flueben ser ${other().name} kun pointene og “noget privat”.`));
  paint();
  draw("fylder/" + (id || "ny"), top(old ? "Ret det, der fylder" : "Noget, der altid fylder", "Tæller med i ugen, men skal ikke krydses af", { back: "indstillinger" }), h("main", null,
    h("form", { onsubmit: doing(async () => { await api(id ? "always/" + id : "always", a); toast("Gemt."); go("indstillinger"); }) },
      h("label", null, "Hvad er det?", h("input", { type: "text", maxlength: 60, required: true, value: a.label, placeholder: "Fx: arbejde", oninput: (e) => { a.label = e.target.value; } })),
      box,
      h("fieldset", null, h("legend", null, "Hvor meget fylder det for dig?"), choice([[1, "Let"], [2, "Mellem"], [3, "Hårdt"]], a.level, (v) => { a.level = v; }, (v) => "l" + v)),
      h("button", { class: "btn wide", type: "submit" }, "Gem")),
    old && h("button", { class: "link", onclick: doing(async () => { if (confirm(`Skal “${old.label}” væk?`)) { await api(`always/${id}/remove`, {}); go("indstillinger"); } }) }, "Fjern")));
}

// -- settings ----------------------------------------------------------------
async function drawSettings(d) {
  d = d || await api("settings");
  const s = d.settings, m = s.medicine;
  const save = (settings, extra) => doing(async () => { d = await api("settings", { settings, ...extra }); S.settings = d.settings; toast("Gemt."); await drawSettings(d); })();
  const toggle = (label, on, set) => h("label", { class: "switch" }, h("input", { type: "checkbox", checked: on, onchange: (e) => set(e.target.checked) }), label);
  // A time is typed or turned in several steps, each of them a change: wait until it is done.
  const at = (label, value, set) => {
    let timer, sent = value;
    const commit = (e) => { clearTimeout(timer); const v = e.target.value; if (v && v !== sent) { sent = v; set(v); } };
    return h("label", null, label, h("input", { type: "time", value, onblur: commit, onchange: (e) => { clearTimeout(timer); timer = setTimeout(commit, 2000, e); } }));
  };
  const weekdays = (w, set) => h("div", { class: "choice" }, DAYS.map((x, i) => h("button", { "aria-label": x, "aria-pressed": String(w.days.includes(i)), onclick: () => set(w.days.includes(i) ? w.days.filter((y) => y !== i) : [...w.days, i]) }, x.slice(0, 2))));
  const quiet = (i, change) => save({ quiet: s.quiet.map((w, j) => (j === i ? { ...w, ...change } : w)) });
  const fresh = { weekday: 0, weeks: "all", daypart: "aften", label: "" };
  const code = { code: "", name: "Køleskab" };
  const select = (options, value, set, label) => h("select", { "aria-label": label, onchange: (e) => set(e.target.value) }, options.map(([v, text]) => h("option", { value: v, selected: String(v) === String(value) }, text)));

  draw("indstillinger", top("Indstillinger", `Kun for ${name(S.me)}`, { back: "" }), h("main", null,
    h("section", { class: "card" }, h("h2", null, "Morgenmedicin"),
      toggle("Vis den hos mig", m.on, (on) => save({ medicine: { on } })),
      m.on && [h("div", { class: "row" }, at("Mind mig", m.remind, (remind) => save({ medicine: { remind } })), at("Og igen", m.again, (again) => save({ medicine: { again } }))),
        toggle(`Sig det til ${other().name}, hvis der stadig mangler et flueben`, m.tell_other, (tell_other) => save({ medicine: { tell_other } })),
        h("p", { class: "label" }, `Hvad må ${other().name} se?`),
        choice([["always", "Altid"], ["missing", "Kun hvis den mangler"], ["never", "Intet"]], m.share, (share) => save({ medicine: { share } })),
        h("p", { class: "soft" }, m.share === "never" ? "Den vises heller ikke på fælles skærme, for dem kan alle trykke på." : "På en fælles skærm kan alle i huset trykke på den og se, hvornår du satte flueben.")],
      h("p", { class: "soft" }, "Appen gemmer kun, at du satte flueben, og hvornår. Aldrig hvad du tager. Det slettes i appen efter en uge. En backup af databasen kan have det lidt længere.")),
    h("section", { class: "card" }, h("h2", null, "Beskeder"),
      !d.messages_ready && h("p", { class: "note" }, "Beskeder er ikke koblet til endnu."),
      choice([["one", "Én samlet om dagen"], ["needed", "Så mange, der er brug for"]], s.messages, (messages) => save({ messages })),
      at("Dagens tre sendes", s.digest, (digest) => save({ digest })),
      h("p", { class: "label" }, "Lad mig være i fred"),
      s.quiet.map((w, i) => h("div", { class: "card" }, weekdays(w, (days) => quiet(i, { days })), h("div", { class: "row" }, at("Fra", w.from, (from) => quiet(i, { from })), at("Til", w.to, (to) => quiet(i, { to })),
        h("button", { class: "round", "aria-label": "Fjern", onclick: () => save({ quiet: s.quiet.filter((_, j) => j !== i) }) }, icon("close"))))),
      h("button", { class: "link", onclick: () => save({ quiet: [...s.quiet, { days: [0, 1, 2, 3, 4], from: "12:00", to: "13:00" }] }) }, "Tilføj et tidsrum")),
    h("section", { class: "card" }, h("h2", null, "Når noget ikke bliver nået"),
      choice([["ask", "Spørg mig, hvad der kom i vejen"], ["offer", `Spørg, om ${other().name} kan tage den`]], s.missed, (missed) => save({ missed }))),
    h("section", { class: "card" }, h("h2", null, "Udseende"),
      choice([["huset", "Huset"], ["stien", "Stien"]], s.view, (view) => save({ view })),
      toggle("Nyt billede hver dag", s.picture_daily, (picture_daily) => save({ picture_daily })),
      toggle("Nye farver hver uge", s.theme_weekly, (theme_weekly) => save({ theme_weekly })),
      toggle("Ugens mission", s.mission, (mission) => save({ mission }))),
    h("section", { class: "card" }, h("h2", null, "Det, der altid fylder"), h("p", { class: "soft" }, "Arbejde og andet, du altid bærer på. Det tæller med i ugens point, men skal ikke krydses af."),
      d.always.map((a) => h("div", { class: "row" }, h("button", { class: "open grow", onclick: () => go("fylder/" + a.id) }, h("b", null, a.label), h("span", { class: "meta" }, h("span", null, alwaysText(a)), h("span", { class: "change" }, "Ret"))))),
      h("button", { class: "btn quiet", onclick: () => go("fylder/ny") }, icon("plus"), "Tilføj")),
    h("section", { class: "card" }, h("h2", null, "Mine faste aftaler"), h("p", { class: "soft" }, `Så har ${other().name} automatisk de opgaver, du ellers skulle nå imens.`),
      d.away.map((a, i) => h("div", { class: "row" }, h("span", { class: "grow" }, h("b", null, a.label), h("br"), `${cap(DAYS[a.weekday])} ${a.daypart}, ${{ all: "hver uge", even: "lige uger", odd: "ulige uger" }[a.weeks]}`),
        h("button", { class: "round", "aria-label": "Fjern " + a.label, onclick: () => save({}, { away: d.away.filter((_, j) => j !== i) }) }, icon("close")))),
      h("label", null, "Ny aftale", h("input", { type: "text", placeholder: "Fx: træning", oninput: (e) => { fresh.label = e.target.value; } })),
      h("div", { class: "row wrap" }, select(DAYS.map((x, i) => [i, cap(x)]), 0, (v) => { fresh.weekday = +v; }, "Dag"),
        select(["morgen", "formiddag", "eftermiddag", "aften"].map((x) => [x, DAYPARTS[x]]), "aften", (v) => { fresh.daypart = v; }, "Tidspunkt"),
        select([["all", "Hver uge"], ["even", "Lige uger"], ["odd", "Ulige uger"]], "all", (v) => { fresh.weeks = v; }, "Uger")),
      h("button", { class: "btn quiet", onclick: () => save({}, { away: [...d.away, fresh] }) }, icon("plus"), "Tilføj aftalen")),
    h("section", { class: "card" }, h("h2", null, "Fælles skærme"), h("p", { class: "soft" }, "Åbn Opgavers skærm på køleskabet, og skriv de seks tal, den viser."),
      d.screens.map((x) => h("div", { class: "row" }, icon("screen"), h("span", { class: "grow" }, x.name, h("span", { class: "meta" }, x.last_seen ? "Sidst brugt " + x.last_seen : "Ny")),
        h("button", { class: "round", "aria-label": "Fjern " + x.name, onclick: doing(async () => drawSettings(await api(`screens/${x.id}/remove`, {}))) }, icon("close")))),
      h("div", { class: "row" }, h("input", { type: "text", inputmode: "numeric", autocomplete: "off", maxlength: 7, placeholder: "Seks tal", "aria-label": "Kode", oninput: (e) => { code.code = e.target.value; } }),
        h("button", { class: "btn quiet", onclick: doing(async () => { const r = await api("screens", code); toast("Skærmen er med nu."); await drawSettings(r); }) }, "Tilknyt"))),
    h("button", { class: "btn quiet wide", onclick: signOut }, "Log ud"),
    h("button", { class: "link", onclick: doing(async () => { if (confirm("Log ud på alle dine enheder?")) { await api("me/sign-out", {}); signIn(); } }) }, "Log ud på alle mine enheder")));
}

// -- sign-in and start -------------------------------------------------------
function signIn(failed) {
  draw("login", top("Opgaver", "Hvem gør hvad, uden diskussioner", { pic: picture("2027-01-01", false) }),
    h("main", null, failed && h("p", { class: "note" }, "Login lykkedes ikke. Prøv igen."), h("a", { class: "btn wide", href: "/login" }, "Log ind")));
}

const signOut = doing(async () => { await api("sign-out", {}); S.me = null; signIn(); });

function chooseMe(d) {
  // Signing in again lets the app find the person by name once the household is there.
  if (!d.people.length) return draw("hvem", top("Næsten klar", "Husstanden er ikke lagt ind endnu"), h("main", null,
    h("a", { class: "btn wide", href: "/login" }, "Prøv igen"),
    h("button", { class: "link", onclick: signOut }, "Log ud")));
  draw("hvem", top("Hvem er du?", "Du vælger kun én gang"), h("main", { class: "choose" }, d.people.map((p) =>
    h("button", { class: "btn wide", disabled: !p.free, onclick: doing(async () => { if (confirm(`Er du ${p.name}? Det kan ikke laves om her i appen.`)) await start(await api("me/claim", { id: p.id })); }) }, p.name)),
    h("button", { class: "link", onclick: signOut }, "Log ud")));
}

const looks = (t) => JSON.stringify({ ...t, time: t.time.slice(0, 2) });
async function load(route, onlyIfChanged) {
  if (!onlyIfChanged) clearInterval(clock);
  const [page, arg] = route.split("/");
  if (!S.today || page === "") {
    const was = shown === "" && S.today;
    S.today = await api("today");
    if (onlyIfChanged && was && looks(was) === looks(S.today)) return;
  }
  if (page === "nu") return drawFocus(+arg);
  if (page === "gjort") return drawDone(arg === "morgen" ? arg : +arg);
  if (page === "fylder") return drawAlways(arg === "ny" ? 0 : +arg);
  if (page === "vis") return drawView();
  if (page === "opgaver") return drawTasks();
  if (page === "opgave") return drawTask(arg === "ny" ? 0 : +arg);
  if (page === "uge") return drawWeek();
  if (page === "indstillinger") return drawSettings();
  drawToday();
}
const show = (onlyIfChanged) => load(here(), onlyIfChanged).catch((e) => {
  if (e.status === 401) return signIn();
  if (shown === here() && S.today) return toast(e.message);
  draw("fejl", top("Opgaver", e.message), h("main", null, h("button", { class: "btn", onclick: () => show() }, "Prøv igen")), S.settings && nav(here()));
});

async function start(d) {
  // A session from before the app knew the person: signing in again finds them by name.
  if (!d.me && d.people.length && arrived !== "ukendt") return location.replace("/login");
  if (!d.me) return chooseMe(d);
  Object.assign(S, { me: d.me, people: d.people, settings: d.settings });
  if (S.settings.view === "ingen") S.settings.view = "huset";
  await show();
}

addEventListener("hashchange", () => S.me && show());
// The other person, or the fridge, may have changed something in the meantime.
const catchUp = () => {
  if (!S.me || document.hidden || here() !== "" || pending) return;
  // Yesterday's page must not be taken for today's, least of all the morning medicine.
  if (S.today && S.today.date !== dateIn(S.today.tz)) {
    S.today = null;
    draw("fejl", top("Opgaver", "Henter dagen …"), nav(""));
  }
  inTurn(() => show(true));
};
document.addEventListener("visibilitychange", catchUp);
// Signed in from another browser meanwhile: then "Hvem er du?" has its answer.
document.addEventListener("visibilitychange", () => {
  if (!S.me && !document.hidden && document.querySelector(".choose")) api("me").then((d) => d.me && start(d)).catch(() => {});
});
setInterval(catchUp, 60000);

const arrived = new URLSearchParams(location.search).get("login");
if (arrived) history.replaceState(null, "", "/");
api("me").then(start).catch((e) => (e.status === 401 ? signIn(arrived === "fejl") : (draw("fejl", top("Opgaver", e.message), h("main", null, h("button", { class: "btn", onclick: () => location.reload() }, "Prøv igen"))))));
