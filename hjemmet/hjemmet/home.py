"""Everything the app knows and does, for one request, on one connection."""

import random
from datetime import date, datetime, timedelta

from psycopg.types.json import Jsonb

from . import config, recipes

DEFAULTS = {
    "weekday_minutes": 45,  # the most a suggested dinner takes Monday to Friday; 0: no limit
    "tags": [],             # only suggest recipes with one of these; none: all of them
    "avoid": [],            # ingredients never suggested
    "always": [],           # ingredients always at home
}
REST_DAYS = 14  # before the same dinner is suggested again


class Invalid(Exception):
    """Something the person can do something about. The text is shown to them."""


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def amount_text(amounts: list[dict]) -> str:
    """[{qty: 2, unit: "dåse"}, {qty: 0.5, unit: None}] -> "2 dåse + 0,5"."""
    out = []
    for a in amounts:
        if a["qty"]:
            out.append(f"{a['qty']:g} {a['unit'] or ''}".strip().replace(".", ","))
    return " + ".join(out)


class Home:
    def __init__(self, conn, now: datetime | None = None):
        self.conn = conn
        self.today = (now or datetime.now(config.TZ)).astimezone(config.TZ).date()

    # -- settings ------------------------------------------------------------

    def settings(self) -> dict:
        return DEFAULTS | self.conn.execute("SELECT settings FROM household").fetchone()["settings"]

    def save_settings(self, new: dict) -> dict:
        # One at a time, so two phones never undo each other's change.
        self.conn.execute("SELECT 1 FROM household FOR UPDATE")
        out = self.settings()
        if "weekday_minutes" in new:
            out["weekday_minutes"] = max(0, min(600, int(new["weekday_minutes"])))
        if "tags" in new:
            out["tags"] = sorted({str(t)[:60] for t in new["tags"]})[:50]
        for key in ("avoid", "always"):
            if key in new:
                out[key] = self._known(new[key], out[key])
        self.conn.execute("UPDATE household SET settings = %s", (Jsonb(out),))
        return out

    def set_always(self, name: str, on: bool) -> None:
        self.conn.execute("SELECT 1 FROM household FOR UPDATE")
        rest = [n for n in self.settings()["always"] if n != name]
        self.save_settings({"always": rest + [name] if on else rest})

    def _known(self, names: list, old: list) -> list[str]:
        """The names as the recipes spell them. One they do not use would silently do nothing."""
        known = {i.casefold(): i for r in recipes.everything() for i in r["ingredients"]}
        out = set()
        for n in names:
            n = str(n).strip()
            if n.casefold() not in known and n not in old:
                raise Invalid(f"Ingen af jeres opskrifter bruger “{n[:40]}”. Vælg en fra listen.")
            out.add(known.get(n.casefold(), n))
        return sorted(out)

    # -- dinners -------------------------------------------------------------

    def dinner(self, day: date) -> dict | None:
        return self.conn.execute("SELECT * FROM dinner WHERE day = %s", (day,)).fetchone()

    def coming_monday(self) -> date:
        """The week to plan: this one, and on a Sunday the next."""
        return monday_of(self.today + timedelta(days=self.today.weekday() == 6))

    def week(self, monday: date) -> dict:
        have = {d["day"]: d for d in self.conn.execute(
            "SELECT * FROM dinner WHERE day BETWEEN %s AND %s", (monday, monday + timedelta(days=6)))}
        days = [monday + timedelta(days=i) for i in range(7)]
        return {"monday": monday, "number": monday.isocalendar().week, "today": self.today,
                "days": [{"day": d, "past": d < self.today, "dinner": have.get(d)} for d in days]}

    def set_dinner(self, day: date, recipe: str | None = None, title: str | None = None) -> None:
        """A recipe, something typed by hand, or neither to clear the day."""
        if abs((day - self.today).days) > 366:
            raise Invalid("Den dag er for langt væk.")
        minutes = None
        if recipe:
            found = recipes.find(recipe)
            if not found:
                raise Invalid("Opskriften findes ikke længere.")
            title, minutes = found["name"], found["minutes"]
        title = (title or "").strip()[:120]
        if not title:
            self.conn.execute("DELETE FROM dinner WHERE day = %s", (day,))
            return
        self.conn.execute(
            "INSERT INTO dinner VALUES (%s, %s, %s, %s) ON CONFLICT (day) DO UPDATE"
            " SET recipe = EXCLUDED.recipe, title = EXCLUDED.title, minutes = EXCLUDED.minutes",
            (day, recipe or None, title, minutes))

    def avoided(self, recipe: dict, settings: dict) -> list[str]:
        avoid = {a.casefold() for a in settings["avoid"]}
        return [i for i in recipe["ingredients"] if i.casefold() in avoid]

    def suggest(self, day: date) -> dict:
        """A recipe for the day: a favourite more often than not, and nothing they just had."""
        s = self.settings()
        limit = s["weekday_minutes"] if day.weekday() < 5 else 0
        fits = [r for r in recipes.everything()
                if not self.avoided(r, s)
                and (not s["tags"] or set(s["tags"]) & set(r["tags"]))
                and (not limit or not r["minutes"] or r["minutes"] <= limit)]
        near = {d["recipe"] for d in self.conn.execute(
            "SELECT recipe FROM dinner WHERE day BETWEEN %s AND %s AND recipe IS NOT NULL",
            (day - timedelta(days=REST_DAYS), day + timedelta(days=REST_DAYS)))}
        fresh = [r for r in fits if r["id"] not in near]
        if not fresh:  # a small collection: only not the same again within the week
            week = monday_of(day)
            near = {d["dinner"]["recipe"] for d in self.week(week)["days"] if d["dinner"]}
            fresh = [r for r in fits if r["id"] not in near]
        if not fresh:
            raise Invalid("Der er ikke flere opskrifter, der passer. Tjek indstillingerne.")
        return random.choices(fresh, [1 + 3 * r["favorite"] + min(r["cook_count"], 5) for r in fresh])[0]

    def swap(self, day: date) -> None:
        self.set_dinner(day, self.suggest(day)["id"])

    def fill(self, monday: date) -> None:
        """Suggests something for each empty day that is not over, as far as the recipes go."""
        empty = [d["day"] for d in self.week(monday)["days"] if not d["dinner"] and not d["past"]]
        for n, day in enumerate(empty):
            try:
                self.swap(day)
            except Invalid:
                if n == 0:
                    raise

    # -- the list ------------------------------------------------------------

    def order(self, monday: date) -> dict:
        """What the week's dinners need, all seven days, so that what is bought stays ticked as days go by."""
        ids = [d["dinner"]["recipe"] for d in self.week(monday)["days"] if d["dinner"] and d["dinner"]["recipe"]]
        known = {r["id"] for r in recipes.everything()} if ids else set()
        lost = [d["dinner"]["title"] for d in self.week(monday)["days"]
                if d["dinner"] and d["dinner"]["recipe"] and d["dinner"]["recipe"] not in known]
        ids = [i for i in ids if i in known]
        need = recipes.call("shopping_list", recipe_ids=ids) if ids else []
        prices = {p["ingredient"]: p for p in recipes.call(
            "estimate_cost", items=[n["ingredient"] for n in need])["lines"]} if need else {}
        marks = {m["name"]: m for m in self.conn.execute("SELECT * FROM mark WHERE week = %s", (monday,))}
        always = set(self.settings()["always"])
        items = []
        for n in need:
            name, amount = n["ingredient"], amount_text(n["amounts"])
            mark, price = marks.get(name), prices.get(name, {})
            state = mark["state"] if mark and mark["amount"] == amount else None
            items.append({"name": name, "amount": amount, "recipes": n["recipes"],
                          "state": "always" if name in always else state,
                          "supplier": price.get("supplier", "nemlig"), "price": price.get("price_per_package")})
        cart = [i for i in items if i["supplier"] == "nemlig" and i["state"] not in ("home", "always")]
        return {"monday": monday, "number": monday.isocalendar().week, "items": items, "lost": lost,
                "total": round(sum(i["price"] or 0 for i in cart)),
                "no_price": sum(i["price"] is None for i in cart),
                "extras": self.conn.execute("SELECT id, title, bought_on IS NOT NULL AS bought FROM extra"
                                            " WHERE bought_on IS NULL OR bought_on = %s ORDER BY id",
                                            (self.today,)).fetchall()}

    def mark(self, monday: date, name: str, amount: str, state: str | None) -> None:
        if state not in ("home", "bought", None):
            raise ValueError
        self.conn.execute("DELETE FROM mark WHERE week = %s AND name = %s", (monday, name))
        if state:
            self.conn.execute("INSERT INTO mark VALUES (%s, %s, %s, %s)", (monday, name[:200], amount[:200], state))

    def add_extra(self, title: str) -> None:
        title = title.strip()[:120]
        if not title:
            raise Invalid("Skriv, hvad der mangler.")
        self.conn.execute("DELETE FROM extra WHERE bought_on < %s", (self.today - timedelta(days=30),))
        self.conn.execute("INSERT INTO extra (title) VALUES (%s)", (title,))

    def buy_extra(self, eid: int, bought: bool) -> None:
        self.conn.execute("UPDATE extra SET bought_on = %s WHERE id = %s", (self.today if bought else None, eid))
