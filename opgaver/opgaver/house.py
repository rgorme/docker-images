"""Everything the app knows and does, for one request, on one connection."""

from copy import deepcopy
from datetime import date, datetime, time, timedelta

from psycopg.types.json import Jsonb

from . import config, plan
from .plan import Invalid

CATEGORIES = ("mad", "toej", "rent", "orden", "barn", "dyr", "papir", "ude")

DEFAULTS = {
    # "one": one collected message a day. "needed": also when something comes up.
    "messages": "one",
    "digest": "07:00",
    "quiet": [
        {"days": [0, 1, 2, 3, 4, 5, 6], "from": "22:00", "to": "07:00"},
    ],
    # What happens to a task that was not done: "ask" me, or "offer" it to the other.
    "missed": "ask",
    "medicine": {
        "on": False, "remind": "07:30", "again": "08:15",
        "tell_other": False,         # tell the other at `again` when it is still not marked
        "share": "missing",          # what the other sees: "always", "missing" or "never"
    },
    "view": "huset",                 # "huset", "stien" or "ingen"
    "theme_weekly": False, "picture_daily": True, "mission": False,
    "mission_done": "",
}


def settings_of(person: dict) -> dict:
    out = deepcopy(DEFAULTS)
    for key, value in person["settings"].items():
        if key == "medicine":
            out[key] |= value
        elif key in out:
            out[key] = value
    return out


def check_settings(new: dict, old: dict) -> dict:
    out = deepcopy(old)
    try:
        for key, value in new.items():
            if key == "medicine":
                for k, v in value.items():
                    if k in ("on", "tell_other"):
                        out[key][k] = bool(v)
                    elif k in ("remind", "again"):
                        out[key][k] = time.fromisoformat(v).strftime("%H:%M")
                    elif k == "share" and v in ("always", "missing", "never"):
                        out[key][k] = v
            elif key == "quiet":
                out[key] = [{"days": sorted({int(d) for d in w["days"] if 0 <= int(d) <= 6}),
                             "from": time.fromisoformat(w["from"]).strftime("%H:%M"),
                             "to": time.fromisoformat(w["to"]).strftime("%H:%M")} for w in value][:12]
            elif key == "digest":
                out[key] = time.fromisoformat(value).strftime("%H:%M")
            elif key in ("theme_weekly", "picture_daily", "mission"):
                out[key] = bool(value)
            elif key == "mission_done":
                out[key] = str(value)[:10]
            elif (key, value) in (("messages", "one"), ("messages", "needed"), ("missed", "ask"),
                                  ("missed", "offer"), ("view", "huset"), ("view", "stien"), ("view", "ingen")):
                out[key] = value
    except (KeyError, TypeError, ValueError, AttributeError):
        raise Invalid("Den indstilling kunne ikke gemmes. Tjek klokkeslættet.") from None
    return out


OCCURRENCE = """
    SELECT o.*, t.title, t.category, t.tags, t.first_step, t.done_when, t.steps, t.daypart, t.rhythm, t.deadline,
           (SELECT coalesce(jsonb_object_agg(e.person_id, jsonb_build_array(e.level, e.minutes)), '{}')
              FROM effort e WHERE e.task_id = t.id) AS effort
      FROM occurrence o JOIN task t ON t.id = o.task_id
"""
TASK = """
    SELECT t.*, (SELECT coalesce(jsonb_object_agg(e.person_id, jsonb_build_array(e.level, e.minutes)), '{}')
                   FROM effort e WHERE e.task_id = t.id) AS effort
      FROM task t
"""


def _effort(row: dict) -> dict:
    row["effort"] = {int(k): tuple(v) for k, v in row["effort"].items()}
    return row


class House:
    def __init__(self, conn, now: datetime | None = None):
        self.conn = conn
        self.now = (now or datetime.now(config.TZ)).astimezone(config.TZ)
        self.today = self.now.date()
        self.midnight = datetime.combine(self.today, time(), config.TZ)
        self.midnight_before = datetime.combine(self.today - timedelta(days=1), time(), config.TZ)
        self.people = {p["id"]: p for p in conn.execute("SELECT * FROM person ORDER BY id")}
        self._relays = None

    # -- small helpers ------------------------------------------------------

    def one(self, sql, *args):
        return self.conn.execute(sql, args).fetchone()

    def all(self, sql, *args):
        return self.conn.execute(sql, args).fetchall()

    def other(self, pid: int) -> int:
        for p in self.people:
            if p != pid:
                return p
        raise Invalid("Der er kun én person i huset endnu.")

    def tasks(self) -> list[dict]:
        return [_effort(t) for t in self.all(TASK + " WHERE t.active ORDER BY t.title")]

    def task(self, tid: int) -> dict:
        t = self.one(TASK + " WHERE t.id = %s AND t.active", tid)
        if not t:
            raise Invalid("Opgaven findes ikke længere.")
        return _effort(t)

    def occ(self, oid: int, status: str | None = "open") -> dict:
        o = self.one(OCCURRENCE + " WHERE o.id = %s FOR UPDATE OF o", oid)
        if not o or (status and o["status"] != status):
            raise Invalid("Den er allerede ordnet. Siden er opdateret nu.")
        return _effort(o)

    def monday(self) -> date:
        return self.today - timedelta(days=self.today.weekday())

    # -- when things are due ------------------------------------------------

    def away(self, pid: int, day: date, daypart: str) -> dict | None:
        for a in self.all("SELECT * FROM away WHERE person_id = %s AND weekday = %s AND daypart = %s",
                          pid, day.weekday(), daypart):
            if plan.in_week(a["weeks"], day):
                return a
        return None

    def owner_for(self, task: dict, day: date) -> tuple[int, int | None]:
        """Who has the task that day, and who they cover for."""
        owner = task["owner_id"]
        if owner is None:
            last = self.one("SELECT coalesce(cover_for, owner_id) AS id FROM occurrence"
                            " WHERE task_id = %s ORDER BY id DESC LIMIT 1", task["id"])
            if last:
                owner = self.other(last["id"])
            else:  # the first time: whoever has the least on the list
                busy = {r["owner_id"]: r["n"] for r in self.all(
                    "SELECT owner_id, count(*) AS n FROM occurrence WHERE status = 'open' GROUP BY 1")}
                owner = min(self.people, key=lambda p: (busy.get(p, 0), task["effort"].get(p, (2, 15)), p))
        if self.away(owner, day, task["daypart"]):
            stand_in = self.other(owner)
            if not self.away(stand_in, day, task["daypart"]):
                return stand_in, owner
        return owner, None

    def open(self, task: dict, day: date, owner: int | None = None) -> dict | None:
        """Opens an occurrence, unless the task already has one."""
        cover = None
        if owner is None:
            owner, cover = self.owner_for(task, day)
        return self.one("INSERT INTO occurrence (task_id, owner_id, cover_for, first_due, due)"
                        " VALUES (%s, %s, %s, %s, %s)"
                        " ON CONFLICT (task_id) WHERE status = 'open' DO NOTHING RETURNING *",
                        task["id"], owner, cover, day, day)

    def schedule(self, task: dict) -> None:
        last = self._last(task["id"])
        if last and last["status"] == "open":
            return
        day = self._due(task, last)
        if day:
            self.open(task, day)

    def _last(self, tid: int, only: str = "") -> dict | None:
        return self.one(f"SELECT status, first_due, closed_at FROM occurrence WHERE task_id = %s {only}"
                        " ORDER BY id DESC LIMIT 1", tid)

    def _due(self, task: dict, last: dict | None) -> date | None:
        closed = last["closed_at"].astimezone(config.TZ).date() if last and last["closed_at"] else None
        # Done late counts for the days it was late, too.
        covered = max(last["first_due"], closed or last["first_due"]) if last else None
        # Only one added ahead of its day can stand for the next; one done late cannot.
        if last and plan.falls_on(task["rhythm"], last["first_due"]):
            closed = None
        return plan.due_date(task["rhythm"], self.today, task["created_on"], covered, closed)

    def rollover(self) -> None:
        """Runs once per day, by whoever comes first."""
        previous = self.one("SELECT max(day) AS day FROM day_log WHERE day < %s", self.today)["day"]
        if not self.one("INSERT INTO day_log VALUES (%s) ON CONFLICT DO NOTHING RETURNING day", self.today):
            return
        self.conn.execute("DELETE FROM medicine WHERE day < %s", (self.today - timedelta(days=7),))
        self.conn.execute("DELETE FROM notice WHERE day < %s", (self.today - timedelta(days=60),))
        self.conn.execute("DELETE FROM session WHERE expires_at < now()")
        self.conn.execute("UPDATE offer SET accepted = false WHERE accepted IS NULL"
                          " AND occurrence_id IS NOT NULL AND made_on < %s", (self.today,))
        asked = set()
        for o in map(_effort, self.all(OCCURRENCE + " WHERE o.status = 'open' AND o.due < %s"
                                       " ORDER BY t.deadline DESC, o.first_due", self.today)):
            if plan.is_routine(o["rhythm"]):
                self.conn.execute("UPDATE occurrence SET status = 'expired' WHERE id = %s", (o["id"],))
                continue
            # A stand-in has it for that day only.
            if o["cover_for"] and not o["started_at"] and not self.away(o["cover_for"], self.today, o["daypart"]):
                self.conn.execute("UPDATE occurrence SET owner_id = cover_for, cover_for = NULL WHERE id = %s", (o["id"],))
                continue
            # Only what was in front of the person counts as not done, and
            # never on a day they said was a low one.
            shown = previous and self.one(
                "SELECT 1 FROM pick p JOIN person_day d USING (person_id, day)"
                " WHERE p.occurrence_id = %s AND p.person_id = %s AND p.day = %s AND NOT d.low",
                o["id"], o["owner_id"], previous)
            if not shown:
                continue
            owner = o["owner_id"]
            self.conn.execute("UPDATE occurrence SET due = %s WHERE id = %s", (self.today, o["id"]))
            if settings_of(self.people[owner])["missed"] == "offer":
                if len(self.people) > 1 and not self.one("SELECT 1 FROM offer WHERE occurrence_id = %s", o["id"]):
                    self.offer(owner, o)
            elif owner not in asked:  # one question a day is plenty
                asked.add(owner)
                self.conn.execute("UPDATE occurrence SET ask = true WHERE id = %s", (o["id"],))
        for t in self.tasks():
            self.schedule(t)

    # -- the day's three ----------------------------------------------------

    def _candidates(self, pid: int) -> list[dict]:
        """Not what the other has been asked to take, unless it has a deadline:
        that stays in sight until there is a yes."""
        rows = map(_effort, self.all(
            OCCURRENCE + " WHERE o.status = 'open' AND o.owner_id = %s AND o.due <= %s AND NOT o.ask"
            " AND (t.deadline OR NOT EXISTS (SELECT 1 FROM offer f WHERE f.occurrence_id = o.id AND f.accepted IS NULL))"
            " AND NOT EXISTS (SELECT 1 FROM pick p WHERE p.occurrence_id = o.id AND p.person_id = %s AND p.day = %s)",
            pid, self.today, pid, self.today))
        out = []
        for o in rows:
            o["level"], o["minutes"] = o["effort"].get(pid, (2, 15))
            o["routine"] = plan.is_routine(o["rhythm"])
            out.append(o)
        return out

    def pick(self, pid: int, oid: int) -> None:
        self.conn.execute("INSERT INTO pick VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (pid, self.today, oid))

    def _pick_if_room(self, pid: int, oid: int) -> None:
        waiting = self.one("SELECT count(*) AS n FROM pick p JOIN occurrence o ON o.id = p.occurrence_id"
                           " WHERE p.person_id = %s AND p.day = %s AND o.status = 'open'", pid, self.today)["n"]
        if waiting < plan.PICKS:
            self.pick(pid, oid)

    def prepare(self) -> None:
        """Makes sure the day exists: occurrences, and the day's three for both."""
        self.rollover()
        for pid in self.people:
            if self.one("INSERT INTO person_day (person_id, day, picked) VALUES (%s, %s, true)"
                        " ON CONFLICT (person_id, day) DO UPDATE SET picked = true WHERE NOT person_day.picked"
                        " RETURNING low", pid, self.today):
                for o in plan.choose(self._candidates(pid)):
                    self.pick(pid, o["id"])

    def set_low(self, pid: int, low: bool) -> None:
        self.prepare()
        self.conn.execute("UPDATE person_day SET low = %s WHERE person_id = %s AND day = %s", (low, pid, self.today))
        self.conn.execute("DELETE FROM pick p USING occurrence o WHERE o.id = p.occurrence_id AND p.person_id = %s"
                          " AND p.day = %s AND o.status = 'open' AND o.started_at IS NULL", (pid, self.today))
        kept = self.one("SELECT count(*) AS n FROM pick WHERE person_id = %s AND day = %s", pid, self.today)["n"]
        for o in plan.choose(self._candidates(pid), max(0, plan.PICKS - kept), low):
            self.pick(pid, o["id"])

    def one_more(self, pid: int, instead_of: int | None = None) -> None:
        low = self.one("SELECT low FROM person_day WHERE person_id = %s AND day = %s", pid, self.today)
        found = plan.choose([c for c in self._candidates(pid) if c["id"] != instead_of], 1, bool(low and low["low"]))
        if not found:
            raise Invalid("Der er ikke mere, der venter på dig i dag.")
        if instead_of:
            self.conn.execute("DELETE FROM pick WHERE person_id = %s AND day = %s AND occurrence_id = %s",
                              (pid, self.today, instead_of))
        self.pick(pid, found[0]["id"])

    # -- doing things -------------------------------------------------------

    def complete(self, pid: int, oid: int) -> None:
        o = self.occ(oid)
        self.conn.execute("UPDATE occurrence SET status = 'done', ask = false, closed_at = %s, closed_by = %s"
                          " WHERE id = %s", (self.now, pid, oid))
        self._closed(o)
        for t in self._next_legs(o["task_id"]):
            self.open(t, self.today)

    def _closed(self, o: dict) -> None:
        """Done or skipped: nobody needs to answer for it any more."""
        self._withdraw(o["id"])
        if o["rhythm"]["type"] == "once" and o["rhythm"]["date"] > self.today.isoformat():
            # Ahead of its date, which must not bring it back.
            self.conn.execute("UPDATE task SET rhythm = jsonb_set(rhythm, '{date}', to_jsonb(%s::text)) WHERE id = %s",
                              (self.today.isoformat(), o["task_id"]))

    def _withdraw(self, oid: int) -> None:
        self.conn.execute("UPDATE offer SET accepted = false WHERE occurrence_id = %s AND accepted IS NULL", (oid,))

    def _next_legs(self, tid: int) -> list[dict]:
        return [_effort(t) for t in self.all(
            TASK + " WHERE t.active AND t.rhythm->>'type' = 'after' AND (t.rhythm->>'task')::int = %s", tid)]

    def reopen(self, oid: int) -> None:
        o = self.occ(oid, "done")
        if o["closed_at"].astimezone(config.TZ).date() != self.today:
            raise Invalid("Den er fra en tidligere dag og kan ikke åbnes igen.")
        if self.one("SELECT 1 FROM occurrence WHERE task_id = %s AND status = 'open'", o["task_id"]):
            raise Invalid("Opgaven er allerede i gang igen.")
        for t in self._next_legs(o["task_id"]):
            self.conn.execute("DELETE FROM occurrence WHERE task_id = %s AND status = 'open' AND first_due = %s"
                              " AND started_at IS NULL AND steps_done = '{}'", (t["id"], self.today))
        self.conn.execute("DELETE FROM thanks WHERE occurrence_id = %s", (oid,))
        self.conn.execute("UPDATE occurrence SET status = 'open', closed_at = NULL, closed_by = NULL WHERE id = %s", (oid,))

    def _moment(self, day: date, clock: str) -> datetime:
        try:
            at = time.fromisoformat(clock)
        except (TypeError, ValueError):
            raise Invalid("Skriv et klokkeslæt.") from None
        moment = datetime.combine(day, at.replace(tzinfo=None), config.TZ)
        if moment > self.now:
            raise Invalid("Det tidspunkt er ikke kommet endnu.")
        return moment

    def done_at(self, oid: int, yesterday: bool, clock: str) -> None:
        """When it was really done: today or yesterday, as far back as the page shows."""
        o = self.occ(oid, "done")
        if o["closed_at"] < self.midnight_before:
            raise Invalid("Den er fra en tidligere dag og kan ikke ændres.")
        day = self.today - timedelta(days=int(yesterday))
        closed = self._moment(day, clock)
        self.conn.execute("UPDATE occurrence SET closed_at = %s, first_due = least(first_due, %s) WHERE id = %s",
                          (closed, day, oid))  # ticked after midnight, it was the day before's
        task = self.one(TASK + " WHERE t.id = %s AND t.active", o["task_id"])
        if task and day != o["closed_at"].astimezone(config.TZ).date():
            # The next one is counted from this day. What nobody has chosen goes if it is no longer due.
            if self._due(task, self._last(task["id"], "AND status <> 'open'")) is None:
                self.conn.execute("DELETE FROM occurrence o WHERE task_id = %s AND status = 'open' AND first_due = %s"
                                  " AND started_at IS NULL AND steps_done = '{}' AND %s"
                                  " AND NOT EXISTS (SELECT 1 FROM pick p WHERE p.occurrence_id = o.id)",
                                  (task["id"], self.today, task["rhythm"]["type"] in ("interval", "weekdays")))
            self.schedule(_effort(task))

    def start(self, oid: int) -> None:
        self.occ(oid)
        self.conn.execute("UPDATE occurrence SET started_at = coalesce(started_at, %s) WHERE id = %s", (self.now, oid))

    def step(self, oid: int, index: int, done: bool) -> None:
        o = self.occ(oid)
        if not 0 <= index < len(o["steps"]):
            raise Invalid("Opgaven er ændret i mellemtiden.")
        ticked = (set(o["steps_done"]) | {index}) if done else (set(o["steps_done"]) - {index})
        self.conn.execute("UPDATE occurrence SET steps_done = %s, started_at = coalesce(started_at, %s) WHERE id = %s",
                          (sorted(ticked), self.now, oid))

    def answer(self, pid: int, oid: int, reason: str, skip: bool) -> None:
        """What got in the way of a task that was not done."""
        o = self.occ(oid)
        if o["owner_id"] != pid:
            raise Invalid("Det er ikke din opgave.")
        if skip:
            self.conn.execute("UPDATE occurrence SET status = 'skipped', ask = false, reason = %s, closed_at = %s,"
                              " closed_by = %s WHERE id = %s", (reason, self.now, pid, oid))
            self._closed(o)
        else:
            self.conn.execute("UPDATE occurrence SET ask = false, reason = %s WHERE id = %s", (reason, oid))
            self._pick_if_room(pid, oid)

    def later(self, pid: int, oid: int, days: int) -> None:
        o = self.occ(oid)
        if o["owner_id"] != pid:
            raise Invalid("Det er ikke din opgave.")
        if not 1 <= days <= 14:
            raise Invalid("Vælg en dag inden for to uger.")
        self.conn.execute("UPDATE occurrence SET due = %s, ask = false WHERE id = %s",
                          (self.today + timedelta(days=days), oid))
        self.conn.execute("DELETE FROM pick WHERE occurrence_id = %s AND day = %s", (oid, self.today))
        self._withdraw(oid)

    def skip(self, pid: int, oid: int) -> None:
        o = self.occ(oid)
        self.conn.execute("UPDATE occurrence SET status = 'skipped', ask = false, closed_at = %s, closed_by = %s"
                          " WHERE id = %s", (self.now, pid, oid))
        self._closed(o)

    def add_to_today(self, pid: int, tid: int) -> None:
        """'I'll do this one today', from the list of all tasks."""
        self.prepare()
        t = self.task(tid)
        o = self.open(t, self.today, pid)
        if not o:
            o = self.one("SELECT * FROM occurrence WHERE task_id = %s AND status = 'open'", tid)
            self.take(pid, o["id"])
        self.pick(pid, o["id"])

    def take(self, pid: int, oid: int) -> None:
        self.occ(oid)
        self.conn.execute("DELETE FROM pick WHERE occurrence_id = %s AND day = %s AND person_id <> %s",
                          (oid, self.today, pid))
        self.conn.execute("UPDATE occurrence SET owner_id = %s, cover_for = NULL, ask = false,"
                          " due = least(due, %s) WHERE id = %s", (pid, self.today, oid))
        self.conn.execute("UPDATE offer SET accepted = (to_id = %s) WHERE occurrence_id = %s AND accepted IS NULL",
                          (pid, oid))

    # -- asking each other --------------------------------------------------

    def offer(self, pid: int, o: dict) -> None:
        if o["owner_id"] != pid:
            raise Invalid("Du kan kun give dine egne opgaver videre.")
        if self.one("SELECT 1 FROM offer WHERE occurrence_id = %s AND accepted IS NULL", o["id"]):
            return
        self.conn.execute("INSERT INTO offer (task_id, occurrence_id, from_id, to_id, made_on)"
                          " VALUES (%s, %s, %s, %s, %s)", (o["task_id"], o["id"], pid, self.other(pid), self.today))
        self.conn.execute("DELETE FROM pick WHERE occurrence_id = %s AND day = %s", (o["id"], self.today))
        self.conn.execute("UPDATE occurrence SET ask = false WHERE id = %s", (o["id"],))

    def reply(self, pid: int, offer_id: int, yes: bool) -> None:
        f = self.one("SELECT * FROM offer WHERE id = %s AND to_id = %s AND accepted IS NULL FOR UPDATE", offer_id, pid)
        if not f:
            raise Invalid("Spørgsmålet er allerede besvaret.")
        self.conn.execute("UPDATE offer SET accepted = %s WHERE id = %s", (yes, offer_id))
        if f["occurrence_id"] is None:
            if yes:
                self.conn.execute("UPDATE task SET owner_id = %s, decided = true WHERE id = %s",
                                  (None if f["turns"] else pid, f["task_id"]))
                if not f["turns"]:
                    self._hand_over(f["task_id"], pid)
        elif yes:
            self.take(pid, f["occurrence_id"])
            self.pick(pid, f["occurrence_id"])
        elif self.one("SELECT 1 FROM occurrence WHERE id = %s AND status = 'open' AND owner_id = %s AND due <= %s",
                      f["occurrence_id"], f["from_id"], self.today):
            self._pick_if_room(f["from_id"], f["occurrence_id"])  # back where it was

    def _hand_over(self, tid: int, owner: int) -> None:
        """Today stays as it is; from tomorrow the new owner has it."""
        self.conn.execute("UPDATE occurrence o SET owner_id = %s, cover_for = NULL WHERE task_id = %s"
                          " AND status = 'open' AND NOT EXISTS (SELECT 1 FROM pick p WHERE p.occurrence_id = o.id"
                          " AND p.day = %s)", (owner, tid, self.today))

    def set_owner(self, pid: int, tid: int, owner: int | None, together: bool) -> str:
        """Taking a task over is free. Giving one away needs a yes, unless they
        sit together (the weekly look)."""
        t = self.task(tid)
        if owner is not None and owner not in self.people:
            raise Invalid("Vælg en af jer.")
        gives = t["owner_id"] == pid and owner != pid or t["owner_id"] is None and owner not in (None, pid)
        self.conn.execute("DELETE FROM offer WHERE task_id = %s AND occurrence_id IS NULL AND accepted IS NULL", (tid,))
        if gives and not together:
            other = self.other(pid)
            self.conn.execute("INSERT INTO offer (task_id, turns, from_id, to_id, made_on) VALUES (%s, %s, %s, %s, %s)",
                              (tid, owner is None, pid, other, self.today))
            return "asked"
        self.conn.execute("UPDATE task SET owner_id = %s, decided = decided OR %s WHERE id = %s", (owner, together, tid))
        if owner is not None:
            self._hand_over(tid, owner)
        return "set"

    def thank(self, pid: int, oid: int) -> None:
        o = self.occ(oid, "done")
        if o["closed_by"] == pid:
            raise Invalid("Du kan kun takke den anden.")
        self.conn.execute("INSERT INTO thanks VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (oid, pid, self.now))

    # -- medicine -----------------------------------------------------------

    def medicine_at(self, pid: int) -> str | None:
        m = self.one("SELECT marked_at FROM medicine WHERE person_id = %s AND day = %s", pid, self.today)
        return m["marked_at"].astimezone(config.TZ).strftime("%H.%M") if m else None

    def mark_medicine(self, pid: int, marked: bool) -> None:
        if marked:  # a second tap never moves the time
            self.conn.execute("INSERT INTO medicine VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                              (pid, self.today, self.now))
        else:
            self.conn.execute("DELETE FROM medicine WHERE person_id = %s AND day = %s", (pid, self.today))

    def medicine_time(self, pid: int, clock: str) -> None:
        """When it was really taken today. Only the person's own page can change it."""
        if not self.one("UPDATE medicine SET marked_at = %s WHERE person_id = %s AND day = %s RETURNING day",
                        self._moment(self.today, clock), pid, self.today):
            raise Invalid("Der er ikke sat flueben i dag.")

    def medicine_seen_by_other(self, pid: int) -> dict | None:
        """What the other may see, as this person chose it."""
        s = settings_of(self.people[pid])["medicine"]
        if not s["on"] or s["share"] == "never":
            return None
        at = self.medicine_at(pid)
        late = self.now.strftime("%H:%M") >= s["remind"]
        if at:
            return {"state": "marked", "at": at} if s["share"] == "always" else None
        return {"state": "missing"} if late else None

    # -- what the pages show ------------------------------------------------

    def show(self, o: dict, viewer: int | None = None) -> dict:
        me = viewer or o["owner_id"]
        level, minutes = o["effort"].get(me, (2, 15))
        if self._relays is None:  # one query for the whole page
            self._relays = {r["task"]: r["title"] for r in self.all(
                "SELECT (rhythm->>'task')::int AS task, title FROM task WHERE active AND rhythm->>'type' = 'after'"
                " ORDER BY id DESC")}
        return {
            "id": o["id"], "task_id": o["task_id"], "title": o["title"], "category": o["category"],
            "first_step": o["first_step"], "done_when": o["done_when"], "daypart": o["daypart"],
            "steps": [{"text": s, "done": i in o["steps_done"]} for i, s in enumerate(o["steps"])],
            "deadline": o["deadline"], "overdue": o["deadline"] and o["first_due"] < self.today, "level": level, "minutes": minutes, "owner": o["owner_id"],
            "cover_for": o["cover_for"], "status": o["status"], "started": o["started_at"] is not None,
            "routine": plan.is_routine(o["rhythm"]),
            "relay": o["rhythm"]["type"] == "after",
            "next": self._relays.get(o["task_id"]),
            "closed_by": o["closed_by"],
            "closed_at": o["closed_at"].astimezone(config.TZ).strftime("%H.%M") if o["closed_at"] else None,
        }

    def day_of(self, pid: int) -> dict:
        picks = [self.show(_effort(o), pid) for o in self.all(
            OCCURRENCE + " JOIN pick p ON p.occurrence_id = o.id WHERE p.person_id = %s AND p.day = %s"
            " AND o.status IN ('open', 'done') AND NOT o.ask", pid, self.today)]
        order = {d: i for i, d in enumerate(("morgen", "formiddag", "eftermiddag", "altid", "aften"))}
        picks.sort(key=lambda o: (order[o["daypart"]], o["id"]))
        waiting = self._candidates(pid)
        # The rest that belongs to today and nobody should be surprised by.
        also = [self.show(o, pid) for o in waiting
                if o["routine"] or o["deadline"] or o["cover_for"] or o["rhythm"]["type"] == "after"]
        # Those already done stay in sight, so a wrong tap can be undone.
        also += [self.show(_effort(o), pid) for o in self.all(
            OCCURRENCE + " WHERE o.status = 'done' AND o.owner_id = %s AND o.closed_at >= %s"
            " AND NOT EXISTS (SELECT 1 FROM pick p WHERE p.occurrence_id = o.id AND p.day = %s)",
            pid, self.midnight, self.today)]
        also.sort(key=lambda o: (order[o["daypart"]], o["id"]))
        low = self.one("SELECT low FROM person_day WHERE person_id = %s AND day = %s", pid, self.today)
        return {"picks": picks, "also": also, "more": len(waiting) > 0, "low": bool(low and low["low"]),
                "all_done": all(p["status"] == "done" for p in picks),
                "also_done": all(o["status"] == "done" for o in also)}

    def done_between(self, start: datetime, end: datetime) -> list[dict]:
        rows = self.all(OCCURRENCE + " WHERE o.status = 'done' AND o.closed_at >= %s AND o.closed_at < %s"
                                     " ORDER BY o.closed_at DESC, o.id DESC", start, end)
        thanked = {r["occurrence_id"] for r in self.all(
            "SELECT occurrence_id FROM thanks JOIN occurrence o ON o.id = occurrence_id"
            " WHERE o.status = 'done' AND o.closed_at >= %s AND o.closed_at < %s", start, end)}
        return [self.show(_effort(o), o["closed_by"]) | {"thanked": o["id"] in thanked} for o in rows]

    def away_on(self, day: date) -> list[dict]:
        return [{"person": a["person_id"], "daypart": a["daypart"], "label": a["label"], "day": day.isoformat()}
                for a in self.all("SELECT * FROM away WHERE weekday = %s ORDER BY id", day.weekday())
                if plan.in_week(a["weeks"], day)]

    def calendar(self) -> dict:
        week = self.today.isocalendar().week
        return {"date": self.today.isoformat(), "tz": config.TZ.key, "time": self.now.strftime("%H:%M"), "week": week,
                "even": week % 2 == 0, "weekday": self.today.weekday(), "away": self.away_on(self.today)}

    def house_done(self, days: dict) -> bool:
        """Only when nothing of today is left, the routines included."""
        return any(d["picks"] for d in days.values()) and all(d["all_done"] and d["also_done"] for d in days.values())

    def today_for(self, pid: int) -> dict:
        self.prepare()
        days = {p: self.day_of(p) for p in self.people}
        s = settings_of(self.people[pid])
        ask = self.one(OCCURRENCE + " WHERE o.ask AND o.status = 'open' AND o.owner_id = %s LIMIT 1", pid)
        offers = self.all("SELECT f.id, f.task_id, f.occurrence_id, f.turns, f.from_id, t.title, t.first_step, e.level,"
                          " e.minutes FROM offer f JOIN task t ON t.id = f.task_id"
                          " LEFT JOIN effort e ON e.task_id = t.id AND e.person_id = f.to_id"
                          " WHERE f.to_id = %s AND f.accepted IS NULL AND t.active ORDER BY f.id", pid)
        asked = self.all("SELECT t.title FROM offer f JOIN task t ON t.id = f.task_id"
                         " WHERE f.from_id = %s AND f.accepted IS NULL AND t.active ORDER BY f.id", pid)
        others = [p for p in self.people if p != pid]
        for p in others:
            del days[p]["low"]  # nobody else's business
        return self.calendar() | {
            "me": pid, "mine": days[pid], "others": {p: days[p] for p in others},
            "ask": self.show(_effort(ask), pid) if ask else None, "offers": offers,
            "asked": [a["title"] for a in asked], "done": self.done_between(self.midnight, self.midnight + timedelta(days=1)),
            "yesterday": self.done_between(self.midnight_before, self.midnight),
            "house_done": self.house_done(days),
            "medicine": {"on": s["medicine"]["on"], "at": self.medicine_at(pid)},
            "medicine_others": {p: m for p in others if (m := self.medicine_seen_by_other(p))},
        }

    def screen(self) -> dict:
        """The shared screen. Guests can see it, so medicine follows each person's own choice."""
        self.prepare()
        days = {p: self.day_of(p) for p in self.people}
        people = []
        for pid, p in self.people.items():
            s = settings_of(p)["medicine"]
            at = self.medicine_at(pid)
            medicine = None
            if s["on"] and s["share"] != "never":
                if at and s["share"] == "missing":
                    medicine = {"state": "private"}
                else:
                    medicine = {"state": "marked", "at": at} if at else {"state": "open"}
            del days[pid]["low"]
            people.append({"id": pid, "name": p["name"], "medicine": medicine} | days[pid])
        return self.calendar() | {"people": people, "house_done": self.house_done(days)}

    def rooms(self) -> list[dict]:
        """Per category: what is still open today, and what was done this week."""
        self.prepare()
        out = {c: {"category": c, "open": 0, "done": 0} for c in CATEGORIES}
        for r in self.all("SELECT t.category, count(*) FILTER (WHERE o.status = 'open' AND o.due <= %s) AS open,"
                          " count(*) FILTER (WHERE o.status = 'done' AND o.closed_at >= %s) AS done"
                          " FROM occurrence o JOIN task t ON t.id = o.task_id"
                          " WHERE o.status = 'open' OR (o.status = 'done' AND o.closed_at >= %s) GROUP BY 1",
                          self.today, monday := datetime.combine(self.monday(), time(), config.TZ), monday):
            if r["category"] in out:
                out[r["category"]] |= r
        return list(out.values())

    def path(self) -> list[dict]:
        """This week, day by day: how much the house got done together."""
        monday = self.monday()
        rows = {r["day"]: r["n"] for r in self.all(
            "SELECT (closed_at AT TIME ZONE %s)::date AS day, count(*) AS n FROM occurrence"
            " WHERE status = 'done' AND closed_at >= %s GROUP BY 1",
            config.TZ.key, datetime.combine(monday, time(), config.TZ))}
        return [{"day": (d := monday + timedelta(days=i)).isoformat(), "done": rows.get(d, 0),
                 "today": d == self.today} for i in range(7)]

    # -- what each always carries -------------------------------------------

    def always(self, viewer: int) -> dict[int, list[dict]]:
        """Per person, with the names the viewer may see."""
        out = {p: [] for p in self.people}
        for a in self.all("SELECT * FROM always ORDER BY id"):
            row = {"label": None, "points": plan.always_points(a["level"], a["hours"])}
            if a["shared"] or a["person_id"] == viewer:
                row |= {"id": a["id"], "label": a["label"], "level": a["level"], "shared": a["shared"],
                        "hours": None if a["hours"] is None else float(a["hours"])}
            out[a["person_id"]].append(row)
        return out

    def always_total(self) -> dict[int, float]:
        out = {p: 0.0 for p in self.people}
        for a in self.all("SELECT person_id, level, hours FROM always"):
            out[a["person_id"]] += plan.always_points(a["level"], a["hours"])
        return out

    def save_always(self, pid: int, data: dict, aid: int | None = None) -> None:
        try:
            label, level = str(data["label"]).strip()[:60], int(data["level"])
            hours = None if data.get("hours") is None else round(float(data["hours"]), 1)
        except (KeyError, TypeError, ValueError):
            raise Invalid("Udfyld navn, farve og timer.") from None
        if not label:
            raise Invalid("Giv det et navn.")
        if level not in (1, 2, 3) or hours is not None and not 0.5 <= hours <= 100:
            raise Invalid("Vælg en farve og mellem en halv og 100 timer om ugen.")
        values = (label, level, hours, bool(data.get("shared")))
        if aid is None:
            if self.one("SELECT count(*) AS n FROM always WHERE person_id = %s", pid)["n"] >= 20:
                raise Invalid("Der er ikke plads til flere. Fjern en først.")
            self.conn.execute("INSERT INTO always (label, level, hours, shared, person_id) VALUES (%s, %s, %s, %s, %s)",
                              (*values, pid))
        elif not self.one("UPDATE always SET label = %s, level = %s, hours = %s, shared = %s"
                          " WHERE id = %s AND person_id = %s RETURNING id", *values, aid, pid):
            raise Invalid("Den findes ikke længere.")

    def remove_always(self, pid: int, aid: int) -> None:
        self.conn.execute("DELETE FROM always WHERE id = %s AND person_id = %s", (aid, pid))

    def week(self) -> dict:
        self.prepare()
        tasks, people = self.tasks(), list(self.people)
        monday = self.monday()
        # On Sunday they look ahead, on other days at the week they are in.
        ahead = monday + timedelta(days=7) if self.today.weekday() >= 5 else monday
        done = {p: {"count": 0, "points": 0} for p in people}
        for o in map(_effort, self.all(OCCURRENCE + " WHERE o.status = 'done' AND o.closed_at >= %s",
                                       datetime.combine(monday, time(), config.TZ))):
            if o["closed_by"] in done:
                done[o["closed_by"]]["count"] += 1
                done[o["closed_by"]]["points"] += o["effort"].get(o["closed_by"], (2, 15))[0]
        review = self.one("SELECT discussions, note FROM week_review WHERE week = %s", monday)
        history = {r["week"]: r["discussions"] for r in self.all(
            "SELECT week, discussions FROM week_review WHERE week >= %s", monday - timedelta(weeks=7))}
        return self.calendar() | {
            "load": plan.load(tasks, people), "done": done,
            "undecided": [t["id"] for t in tasks if not t["decided"]],
            "suggestions": plan.suggest(tasks, people, always=self.always_total()),
            "ahead": {"week": ahead.isocalendar().week, "even": ahead.isocalendar().week % 2 == 0,
                      "away": [a for i in range(7) for a in self.away_on(ahead + timedelta(days=i))]},
            "review": review or {"discussions": None, "note": ""},
            "history": [{"week": (w := monday - timedelta(weeks=i)).isocalendar().week, "discussions": history.get(w)}
                        for i in range(3, -1, -1)],
            "pause": self.pause(), "tasks": tasks, "path": self.path(),
        }

    def pause(self) -> bool:
        """One of them has not used the app for a week, nor got anything done on
        the shared screen. Never says who."""
        since = self.now - timedelta(days=7)
        active = {r["closed_by"] for r in self.all(
            "SELECT DISTINCT closed_by FROM occurrence WHERE status = 'done' AND closed_at >= %s", since)}
        return any(p["last_seen"] and p["last_seen"] < since and pid not in active for pid, p in self.people.items())

    # -- tasks --------------------------------------------------------------

    def save_task(self, pid: int, data: dict, tid: int | None = None) -> int:
        try:
            title = str(data["title"]).strip()[:120]
            steps = [s for s in (str(x).strip()[:200] for x in data.get("steps", [])) if s][:12]
            tags = sorted({t for t in (str(x).strip().lower()[:30] for x in data.get("tags", [])) if t})[:8]
            category, daypart = data["category"], data["daypart"]
            first_step = str(data.get("first_step", "")).strip()[:200]
            done_when = str(data.get("done_when", "")).strip()[:300]
        except (KeyError, TypeError):
            raise Invalid("Opgaven mangler noget. Prøv igen.") from None
        if not title:
            raise Invalid("Giv opgaven et navn.")
        if category not in CATEGORIES or daypart not in plan.DAYPARTS:
            raise Invalid("Vælg, hvor opgaven hører til, og hvornår på dagen.")
        rhythm = plan.check_rhythm(data.get("rhythm"))
        if rhythm["type"] == "after":
            self._check_relay(rhythm["task"], tid)
        values = (title, category, tags, first_step, done_when, steps, daypart, Jsonb(rhythm), bool(data.get("deadline")))
        if tid is None:
            tid = self.one("INSERT INTO task (title, category, tags, first_step, done_when, steps, daypart, rhythm,"
                           " deadline, owner_id, created_on) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                           " RETURNING id", *values, pid, self.today)["id"]
            self.schedule(self.task(tid))
            new = self.one("SELECT id FROM occurrence WHERE task_id = %s AND owner_id = %s AND status = 'open'", tid, pid)
            day = self.one("SELECT 1 FROM person_day WHERE person_id = %s AND day = %s AND picked", pid, self.today)
            chosen = self.one("SELECT count(*) AS n FROM pick WHERE person_id = %s AND day = %s", pid, self.today)["n"]
            if new and day and chosen < plan.PICKS and not plan.is_routine(rhythm):
                self.pick(pid, new["id"])  # the day was already chosen, with room to spare
        else:
            old = self.task(tid)
            self.conn.execute("UPDATE task SET title = %s, category = %s, tags = %s, first_step = %s, done_when = %s,"
                              " steps = %s, daypart = %s, rhythm = %s, deadline = %s WHERE id = %s", (*values, tid))
            if old["steps"] != steps:
                self.conn.execute("UPDATE occurrence SET steps_done = '{}' WHERE task_id = %s AND status = 'open'", (tid,))
            if old["rhythm"] != rhythm:
                self._new_rhythm(tid)
        return tid

    def _new_rhythm(self, tid: int) -> None:
        """The new rhythm counts from today. What is open but not due by it goes."""
        self.conn.execute("UPDATE task SET created_on = %s WHERE id = %s", (self.today, tid))
        task = self.task(tid)
        if task["rhythm"]["type"] in ("weekdays", "interval", "once"):
            self.conn.execute("DELETE FROM occurrence WHERE task_id = %s AND status = 'open' AND started_at IS NULL"
                              " AND %s", (tid, self._due(task, self._last(tid, "AND status <> 'open'")) is None))
        self.schedule(task)

    def _check_relay(self, before: int, tid: int | None) -> None:
        seen = {tid}
        while before is not None:
            if before in seen:
                raise Invalid("Stafetten bider sig selv i halen. Vælg en anden opgave at komme efter.")
            seen.add(before)
            r = self.task(before)["rhythm"]
            before = r["task"] if r["type"] == "after" else None

    def set_effort(self, pid: int, tid: int, level: int, minutes: int) -> None:
        self.task(tid)
        try:
            level, minutes = int(level), int(minutes)
        except (TypeError, ValueError):
            level = 0
        if level not in (1, 2, 3) or not 1 <= minutes <= 600:
            raise Invalid("Vælg en farve og et antal minutter.")
        self.conn.execute("INSERT INTO effort VALUES (%s, %s, %s, %s) ON CONFLICT (task_id, person_id)"
                          " DO UPDATE SET level = excluded.level, minutes = excluded.minutes", (tid, pid, level, minutes))

    def archive(self, tid: int) -> None:
        self.task(tid)
        if self._next_legs(tid):
            raise Invalid("En anden opgave kommer efter denne i en stafet. Ret den først.")
        self.conn.execute("UPDATE task SET active = false WHERE id = %s", (tid,))
        self.conn.execute("UPDATE occurrence SET status = 'skipped', ask = false, closed_at = %s"
                          " WHERE task_id = %s AND status = 'open'", (self.now, tid))
        self.conn.execute("DELETE FROM offer WHERE task_id = %s AND accepted IS NULL", (tid,))

    def save_review(self, discussions, note) -> None:
        if discussions not in (None, 0, 1, 2):
            raise Invalid("Vælg et af de tre svar.")
        self.conn.execute("INSERT INTO week_review VALUES (%s, %s, %s) ON CONFLICT (week) DO UPDATE"
                          " SET discussions = excluded.discussions, note = excluded.note",
                          (self.monday(), discussions, str(note or "").strip()[:2000]))

    def save_away(self, pid: int, rows: list) -> None:
        try:
            clean = [(pid, int(r["weekday"]), r["weeks"], r["daypart"], str(r["label"]).strip()[:60]) for r in rows][:14]
        except (KeyError, TypeError, ValueError):
            clean = [(pid, 9, "", "", "")]
        if any(not 0 <= d <= 6 or w not in ("all", "even", "odd") or p not in plan.DAYPARTS[:4] or not label
               for _, d, w, p, label in clean):
            raise Invalid("Udfyld dag, tidspunkt og navn på aftalen.")
        self.conn.execute("DELETE FROM away WHERE person_id = %s", (pid,))
        for row in clean:
            self.conn.execute("INSERT INTO away (person_id, weekday, weeks, daypart, label) VALUES (%s, %s, %s, %s, %s)", row)
