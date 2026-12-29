import { h, icon, api, cap, weekday, dateText, plusDays, list } from "./lib.js";

const app = document.getElementById("app");
let opgaver = "";        // the task app's address, from the first answer
const seen = { mad: null, bestilling: null };  // the week each page shows; null: the one to plan

// -- messages at the bottom --------------------------------------------------
let timer;
function toast(text) {
  const el = document.getElementById("toast");
  el.textContent = text;
  clearTimeout(timer);
  timer = setTimeout(() => { el.textContent = ""; }, 5000);
}

/** Runs something from a click, one at a time and in order, with the error shown. */
let queue = Promise.resolve();
const doing = (fn) => (e) => {
  e.preventDefault();
  const button = e.submitter || e.currentTarget;
  button.disabled = true;
  queue = queue.then(() => fn(e)).catch((err) => (err.status === 401 ? signIn() : toast(err.message)))
    .finally(() => { button.disabled = false; });
};

// -- sign-in -----------------------------------------------------------------
/** Authentik lets them straight in when they are already signed in to Opgaver. */
function signIn(force) {
  if (force || !new URLSearchParams(location.search).has("login")) {
    try { sessionStorage.setItem("to", location.hash); } catch { /* then they land on the first page */ }
    location.href = "/login";
    return;
  }
  const failed = new URLSearchParams(location.search).get("login") !== "ud";
  app.replaceChildren(h("main", null, h("h1", null, "Hjemmet"),
    h("p", null, failed ? "Du blev ikke logget ind. Prøv igen." : "Du er logget ud."),
    h("button", { class: "btn", onclick: () => signIn(true) }, "Log ind")));
}

// -- the frame ---------------------------------------------------------------
const here = () => location.hash.slice(1);
const go = (to) => { if (here() === to) load(); else location.hash = to; };

let shown = null;
function draw(route, title, sub, ...parts) {
  if (route !== here()) return; // an answer that comes after they moved on
  const page = route.split("/")[0], inside = ["opskrift", "vaelg", "indstillinger"].includes(page);
  const unfolded = shown === route && !!app.querySelector("details[open]");
  const buttons = () => [...app.querySelectorAll("button, a, input")];
  const at = shown === route ? buttons().indexOf(document.activeElement) : -1, y = scrollY;
  app.replaceChildren(
    h("header", { class: "top" }, h("div", null,
      h("div", { class: "row" },
        inside && h("button", { class: "round", "aria-label": "Tilbage", onclick: () => history.back() }, icon("back")),
        h("div", { class: "grow" }, h("h1", { tabindex: "-1" }, title), sub && h("p", null, sub)),
        !inside && h("a", { class: "round", href: "#indstillinger", "aria-label": "Indstillinger" }, icon("settings"))),
      !inside && opgaver && h("div", { class: "apps" }, h("span", { "aria-current": "page" }, "Hjemmet"), h("a", { href: opgaver }, "Opgaver")))),
    h("main", null, parts),
    h("nav", { "aria-label": "Sider" }, h("div", null, [["", "day", "I dag"], ["mad", "mad", "Madplan"], ["bestilling", "kurv", "Bestilling"]]
      .map(([to, ic, text]) => h("a", { href: "#" + to, "aria-current": to === page && "page" }, icon(ic), text)))));
  if (unfolded) app.querySelector("details")?.setAttribute("open", "");
  if (shown !== route) { scrollTo(0, 0); if (shown !== null) app.querySelector("h1").focus({ preventScroll: true }); }
  else { scrollTo(0, y); if (at >= 0) buttons()[at]?.focus({ preventScroll: true }); }
  shown = route;
}

const minutes = (d) => (d.minutes ? `${d.minutes} minutter` : "");
// Opens in CookBook. Only a recipe that has no link there is shown here.
// An iPad calls itself a Mac, but a Mac has no touch screen.
const inApp = /iPhone|iPad/.test(navigator.userAgent) || (/Mac/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
const recipeLink = (r, id, props, ...text) => (r.app_link && inApp ? h("a", { ...props, href: r.app_link }, text)
  : r.link ? h("a", { ...props, href: r.link, target: "_blank", rel: "noreferrer" }, text)
  : h("a", { ...props, href: "#opskrift/" + id }, text));
const field = (name) => (e) => e.currentTarget.elements[name].value.trim();

// -- today -------------------------------------------------------------------
async function todayPage() {
  const t = await api("today");
  opgaver = t.opgaver;
  const d = t.dinner;
  draw("", cap(weekday(t.date)), dateText(t.date),
    h("section", { class: "card sun" }, h("h2", null, "Aftensmad"),
      h("p", { class: "big" }, d ? d.title : "Ikke planlagt"), d && d.minutes && h("p", null, minutes(d)),
      h("div", { class: "row wrap" },
        d && d.recipe && recipeLink(d, d.recipe, { class: "btn" }, d.link ? "Åbn i CookBook" : "Se opskriften"),
        h("a", { class: d && d.recipe ? "btn quiet" : "btn", href: "#vaelg/" + t.date }, d ? "Vælg noget andet" : "Vælg en ret"))),
    h("section", { class: "card" }, h("h2", null, "I morgen"),
      h("p", null, t.tomorrow ? t.tomorrow.title + (t.tomorrow.minutes ? ", " + minutes(t.tomorrow) : "") : "Ikke planlagt"),
      !t.tomorrow && h("a", { class: "btn quiet", href: "#vaelg/" + plusDays(t.date, 1) }, "Vælg en ret")));
}

// -- the week ----------------------------------------------------------------
const weekPicker = (page, w) => h("div", { class: "row" },
  h("button", { class: "round", "aria-label": "Forrige uge", onclick: () => { seen[page] = plusDays(w.monday, -7); load(); } }, icon("back")),
  h("h2", null, "Uge " + w.number),
  h("button", { class: "round", "aria-label": "Næste uge", onclick: () => { seen[page] = plusDays(w.monday, 7); load(); } }, icon("next")),
  h("span", { class: "soft" }, `${dateText(w.monday)} til ${dateText(plusDays(w.monday, 6))}`));

const dayLink = (day, d, ...text) => (d && d.recipe ? recipeLink(d, d.recipe, { class: "open" }, text)
  : h("a", { class: "open", href: "#vaelg/" + day }, text));

function drawWeek(w) {
  const empty = w.days.some((d) => !d.past && !d.dinner);
  draw("mad", "Madplan", null, weekPicker("mad", w),
    h("section", null, w.days.map(({ day, past, dinner: d }) =>
      h("div", { class: "day" + (day === w.today ? " now" : past ? " past" : "") },
        dayLink(day, d, h("span", { class: "soft" }, cap(weekday(day))), h("b", null, d ? d.title : "Vælg en ret"),
          d && d.minutes && h("span", { class: "soft" }, minutes(d))),
        !past && h("div", { class: "row" },
          h("button", { class: "chip", "aria-label": "Foreslå en ret til " + weekday(day), onclick: doing(async () => drawWeek(await api(`day/${day}/swap`, {}))) }, "Foreslå"),
          h("a", { class: "round", href: "#vaelg/" + day, "aria-label": "Vælg selv til " + weekday(day) }, icon("next")))))),
    h("div", { class: "row wrap" },
      empty && h("button", { class: "btn", onclick: doing(async () => drawWeek(await api(`week/${w.monday}/fill`, {}))) }, "Foreslå resten af ugen"),
      h("button", { class: "btn quiet", onclick: () => { seen.bestilling = w.monday; go("bestilling"); } }, "Se bestillingen")));
}
const weekPage = async () => drawWeek(await api("week" + (seen.mad ? "/" + seen.mad : "")));

// -- choosing a dinner -------------------------------------------------------
async function choosePage(day) {
  const route = "vaelg/" + day;
  const save = (body) => doing(async () => { await api("day/" + day, body); history.back(); });
  let all = [], trouble = "";
  try { all = (await api("recipes")).recipes; } catch (e) { if (e.status !== 503) throw e; trouble = e.message; }
  all.sort((a, b) => b.favorite - a.favorite || a.name.localeCompare(b.name, "da"));
  const results = h("div", { class: "lines" });
  const show = (q) => {
    const found = all.filter((r) => [r.name, ...r.tags].join(" ").toLowerCase().includes(q));
    results.replaceChildren(...found.slice(0, 60).map((r) => h("div", { class: "row" },
      h("button", { class: "open", onclick: save({ recipe: r.id }) }, h("b", null, r.name), h("div", { class: "soft" },
        [minutes(r), r.favorite && "favorit", r.avoid.length && "indeholder " + list(r.avoid)].filter(Boolean).join(", "))),
      recipeLink(r, r.id, { class: "round", "aria-label": "Se opskriften på " + r.name }, icon("next")))));
    results.hidden = !found.length;
  };
  show("");
  draw(route, "Vælg aftensmad", cap(weekday(day)) + " " + dateText(day),
    trouble && h("p", { class: "warn", role: "alert" }, trouble),
    h("form", { onsubmit: (e) => save({ title: field("title")(e) })(e) },
      h("input", { name: "title", maxlength: "120", required: true, "aria-label": "Noget uden opskrift", placeholder: "Uden opskrift, fx rester" }), h("button", { class: "btn quiet" }, "Gem")),
    h("input", { type: "search", "aria-label": "Søg i opskrifterne", placeholder: "Søg i opskrifterne", oninput: (e) => show(e.target.value.trim().toLowerCase()) }),
    results,
    h("button", { class: "link", onclick: save({}) }, "Ryd dagen"));
}

async function recipePage(id) {
  const r = await api("recipes/" + encodeURIComponent(id));
  draw("opskrift/" + id, r.name, [minutes(r), r.servings].filter(Boolean).join(", "), h("div", { class: "two" },
    h("section", null, h("h2", null, "Sådan gør du"), h("ol", { class: "recipe" }, r.directions.map((d) => h("li", null, d)))),
    h("section", null, h("h2", null, "Ingredienser"), r.sections.map((s) => [s.title && h("h3", null, s.title),
      h("ul", { class: "recipe" }, s.ingredients.map((i) => h("li", null, i.line)))]))));
}

// -- the list ----------------------------------------------------------------
async function orderPage() { drawOrder(await api("order" + (seen.bestilling ? "/" + seen.bestilling : ""))); }

function drawOrder(o) {
  const mark = (i, state) => doing(async () => drawOrder(await api(`order/${o.monday}/mark`, { name: i.name, amount: i.amount, state })));
  const always = (i, on) => doing(async () => drawOrder(await api(`order/${o.monday}/always`, { name: i.name, always: on })));
  const tick = (on, name, sub, onclick) => h("button", { class: "open item", "aria-pressed": String(on), onclick },
    h("span", { class: "tick" }, icon("check")), h("span", { class: "name" }, name, sub && h("span", { class: "soft" }, sub)));
  const line = (i) => h("div", { class: "row", title: list(i.recipes) },
    tick(i.state === "bought", i.name, i.amount, mark(i, i.state === "bought" ? null : "bought")),
    i.state !== "bought" && h("button", { class: "chip", "aria-label": "Vi har " + i.name, onclick: mark(i, "home") }, "Har vi"));
  const kept = (i) => h("div", { class: "row" }, h("span", { class: "open" }, i.name),
    i.state === "always" ? h("button", { class: "chip", "aria-label": `Vi har ikke altid ${i.name}`, onclick: always(i, false) }, "Ikke altid")
      : [h("button", { class: "chip", "aria-label": `Vi har altid ${i.name}`, onclick: always(i, true) }, "Altid"),
        h("button", { class: "chip", "aria-label": `Vi mangler ${i.name}`, onclick: mark(i, null) }, "Mangler")]);
  const home = o.items.filter((i) => i.state === "home" || i.state === "always");
  const need = o.items.filter((i) => !home.includes(i));
  const nemlig = need.filter((i) => i.supplier === "nemlig"), other = need.filter((i) => i.supplier !== "nemlig");
  const left = nemlig.filter((i) => i.state !== "bought").length + o.extras.filter((x) => !x.bought).length;
  draw("bestilling", "Næste bestilling", "hos nemlig", weekPicker("bestilling", o),
    o.lost.length > 0 && h("p", { class: "warn" }, `Opskriften findes ikke længere: ${list(o.lost)}. Varerne er ikke med på listen.`),
    h("div", { class: "two" },
      h("section", null,
        h("h2", null, left ? `${left} ${left === 1 ? "vare" : "varer"} mangler` : nemlig.length || o.extras.length ? "Alt er lagt i kurven" : "Listen er tom"),
        !o.items.length && h("p", null, "Vælg ugens retter i madplanen, så kommer varerne her."),
        o.total > 0 && h("p", { class: "soft" }, `Cirka ${o.total.toLocaleString("da-DK")} kr., regnet med én pakke af hver vare.` + (o.no_price ? ` ${o.no_price} uden kendt pris.` : "")),
        nemlig.length + o.extras.length > 0 && h("div", { class: "lines" }, nemlig.map(line),
          o.extras.map((x) => h("div", { class: "row" }, tick(x.bought, x.title, "", doing(async () => { await api("extra/" + x.id, { bought: !x.bought }); await orderPage(); }))))),
        h("form", { onsubmit: (e) => { const title = field("title")(e); doing(async () => { await api("extra", { title }); await orderPage(); })(e); } },
          h("input", { name: "title", maxlength: "120", required: true, "aria-label": "Tilføj en vare", placeholder: "Tilføj en vare" }), h("button", { class: "btn quiet" }, "Tilføj")),
        h("div", { class: "card" }, h("p", null, "Kurven bliver ikke fyldt automatisk endnu. Læg varerne i hos nemlig, og kryds dem af her."),
          h("a", { class: "btn", href: "https://www.nemlig.com", target: "_blank", rel: "noreferrer" }, "Åbn nemlig.com"))),
      h("section", null,
        other.length > 0 && [h("h2", null, "Fra den store tur"), h("p", { class: "soft" }, "Køber I normalt i Bilka. Tjek, om I har dem."), h("div", { class: "lines" }, other.map(line))],
        home.length > 0 && h("details", { open: !need.length }, h("summary", null, `Har I hjemme (${home.length})`), h("div", { class: "lines" }, home.map(kept))))));
}

// -- settings ----------------------------------------------------------------
async function settingsPage() { drawSettings(await api("settings")); }

function drawSettings({ settings: s, tags, ingredients }) {
  const save = (change) => doing(async () => { drawSettings(await api("settings", change)); toast("Gemt."); });
  const names = (key) => [
    s[key].length > 0 && h("div", { class: "choice" }, s[key].map((n) => h("button", { "aria-label": "Fjern " + n, onclick: save({ [key]: s[key].filter((x) => x !== n) }) }, n, icon("close")))),
    h("form", { onsubmit: (e) => save({ [key]: [...s[key], field("name")(e)] })(e) },
      h("input", { name: "name", list: "ingredients", required: true, autocomplete: "off", "aria-label": "Ingrediens", placeholder: "Ingrediens" }), h("button", { class: "btn quiet" }, "Tilføj"))];
  draw("indstillinger", "Indstillinger", null,
    h("datalist", { id: "ingredients" }, ingredients.map((i) => h("option", { value: i }))),
    h("section", null, h("h2", null, "Det spiser vi ikke"),
      h("p", { class: "soft" }, "Retter med disse ingredienser bliver ikke foreslået. Ved allergi skal I altid selv læse opskriften."), names("avoid")),
    h("section", null, h("h2", null, "Det har vi altid"), h("p", { class: "soft" }, "Kommer ikke med i bestillingen."), names("always")),
    h("section", null, h("h2", null, "Hverdage"),
      h("form", { onsubmit: (e) => save({ weekday_minutes: Number(field("m")(e)) })(e) },
        h("label", null, "Højst så mange minutter", h("input", { name: "m", type: "number", min: "0", max: "600", required: true, value: String(s.weekday_minutes) })), h("button", { class: "btn quiet" }, "Gem")),
      h("p", { class: "soft" }, "0 betyder ingen grænse.")),
    tags.length > 0 && h("section", null, h("h2", null, "Hvad er aftensmad?"),
      h("p", { class: "soft" }, "Vælg de mærker, forslagene skal komme fra. Uden valg bruges alle opskrifter."),
      h("div", { class: "choice" }, tags.map((t) => { const on = s.tags.includes(t);
        return h("button", { "aria-pressed": String(on), onclick: save({ tags: on ? s.tags.filter((x) => x !== t) : [...s.tags, t] }) }, t); }))),
    h("button", { class: "btn quiet", onclick: doing(async () => { await api("sign-out", {}); history.replaceState(null, "", "/?login=ud"); signIn(); }) }, "Log ud"));
}

// -- which page --------------------------------------------------------------
const PAGES = { "": todayPage, mad: weekPage, bestilling: orderPage, vaelg: choosePage, opskrift: recipePage, indstillinger: settingsPage };
async function load() {
  const route = here(), [page, ...rest] = route.split("/");
  if (!PAGES[page]) return go("");
  try { await PAGES[page](decodeURIComponent(rest.join("/"))); } catch (e) {
    if (e.status === 401) return signIn();
    if (shown === route) return toast(e.message);
    draw(route, "Hjemmet", null, h("p", { class: "warn", role: "alert" }, e.message), h("button", { class: "btn", onclick: load }, "Prøv igen"));
  }
}

async function start() {
  if (location.search === "?login=ok") {
    // Only when the session holds, or signing in would go round and round.
    try { opgaver = (await api("today")).opgaver; } catch (e) { if (e.status === 401) return signIn(); }
    let to = "";
    try { to = sessionStorage.getItem("to") || ""; sessionStorage.removeItem("to"); } catch { /* the first page */ }
    history.replaceState(null, "", "/" + to);
  } else if (here()) {
    api("today").then((t) => { opgaver = t.opgaver; if (!app.querySelector(".apps")) load(); }).catch(() => {});
  }
  addEventListener("hashchange", load);
  // The other phone may have changed something meanwhile.
  document.addEventListener("visibilitychange", () => { if (!document.hidden && ["", "mad", "bestilling"].includes(here())) load(); });
  load();
}
start();
