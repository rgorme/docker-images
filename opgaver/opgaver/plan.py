"""The rules, without a database: when a task is due, what goes in the day's
three, and how the week is shared.

A rhythm is one of
  {"type": "weekdays", "days": [0..6], "weeks": "all" | "even" | "odd"}
  {"type": "interval", "days": n, "start": "YYYY-MM-DD"}   n days after it was last done
  {"type": "once", "date": "YYYY-MM-DD"}
  {"type": "after", "task": id}                            the next leg of a relay
  {"type": "need"}                                         only when somebody adds it
Monday is 0. Even and odd are ISO week numbers.
"""

from datetime import date, time, timedelta

DAYPARTS = ("morgen", "formiddag", "eftermiddag", "aften", "altid")
PICKS = 3


class Invalid(ValueError):
    """The message is shown to the user, so it is in Danish."""


def in_week(weeks: str, day: date) -> bool:
    return weeks == "all" or (day.isocalendar().week % 2 == 0) == (weeks == "even")


def check_rhythm(r) -> dict:
    """Returns the rhythm with known fields only."""
    try:
        kind = r["type"]
        if kind == "weekdays":
            days = sorted({int(d) for d in r["days"]})
            weeks = r.get("weeks", "all")
            if not days or days[0] < 0 or days[-1] > 6 or weeks not in ("all", "even", "odd"):
                raise Invalid("Vælg mindst én ugedag.")
            return {"type": kind, "days": days, "weeks": weeks}
        if kind == "interval":
            n = int(r["days"])
            if not 1 <= n <= 730:
                raise Invalid("Antal dage skal være mellem 1 og 730.")
            start = r.get("start")
            return {"type": kind, "days": n} | ({"start": date.fromisoformat(start).isoformat()} if start else {})
        if kind == "once":
            return {"type": kind, "date": date.fromisoformat(r["date"]).isoformat()}
        if kind == "after":
            return {"type": kind, "task": int(r["task"])}
        if kind == "need":
            return {"type": kind}
    except (KeyError, TypeError, ValueError) as e:
        if isinstance(e, Invalid):
            raise
    raise Invalid("Vælg, hvor ofte opgaven kommer.")


def is_routine(r: dict) -> bool:
    """Something of nearly every day. Not done yesterday means nothing today."""
    if r["type"] == "weekdays":
        return len(r["days"]) >= 5 and r["weeks"] == "all"
    return r["type"] == "interval" and r["days"] == 1


def falls_on(r: dict, day: date) -> bool:
    """Whether the day is one of the rhythm's own weekdays."""
    return r["type"] == "weekdays" and day.weekday() in r["days"] and in_week(r["weeks"], day)


def due_date(r: dict, today: date, created: date, last_due: date | None, last_closed: date | None) -> date | None:
    """The date a new occurrence is due, or None if none is due by today.

    Only for a task without an open occurrence. last_* belong to its latest one;
    for weekdays, last_closed is only given when that one was done ahead of its day.
    """
    kind = r["type"]
    if kind == "weekdays":
        reach = 0 if is_routine(r) else 6
        for back in range(reach + 1):
            day = today - timedelta(days=back)
            if day < created or (last_due and day <= last_due):
                return None
            if falls_on(r, day):
                # Once a week and done a day or two early: that was it.
                early = last_closed and len(r["days"]) == 1 and (day - last_closed).days <= 2
                return None if early else day
        return None
    if kind == "interval":
        if last_closed:
            day = last_closed + timedelta(days=r["days"])
        else:
            day = date.fromisoformat(r["start"]) if r.get("start") else created
        return today if day <= today else None
    if kind == "once":
        day = date.fromisoformat(r["date"])
        return day if day <= today and not (last_due and day <= last_due) else None
    return None


def per_week(task: dict, by_id: dict, seen=()) -> float:
    """How many times a task comes up in an average week."""
    r = task["rhythm"]
    if r["type"] == "weekdays":
        return len(r["days"]) * (1 if r["weeks"] == "all" else 0.5)
    if r["type"] == "interval":
        return 7 / r["days"]
    if r["type"] == "after" and r["task"] in by_id and task["id"] not in seen:
        return per_week(by_id[r["task"]], by_id, (*seen, task["id"]))
    return 0


def choose(candidates: list[dict], count: int = PICKS, low: bool = False) -> list[dict]:
    """The occurrences to put in front of a person, most important first.

    Each candidate has deadline, routine, level, minutes and first_due. Real
    deadlines always come first. After that, normally: what is not a daily
    routine, oldest first, and only one hard task as long as there is something
    else. On a low day: the easiest.
    """
    if low:
        return sorted(candidates, key=lambda c: (not c["deadline"], c["level"], c["minutes"], c["first_due"]))[:count]
    ordered = sorted(candidates, key=lambda c: (not c["deadline"], c["routine"], c["first_due"], c["level"]))
    chosen, hard = [], []
    for c in ordered:
        if c["level"] == 3 and not c["deadline"] and any(x["level"] == 3 for x in chosen):
            hard.append(c)
        else:
            chosen.append(c)
    return (chosen + hard)[:count]


def load(tasks: list[dict], people: list[int]) -> dict[int, dict]:
    """Points and minutes per person in an average week, each by their own measure."""
    by_id = {t["id"]: t for t in tasks}
    out = {p: {"points": 0.0, "minutes": 0.0} for p in people}
    for t in tasks:
        times = per_week(t, by_id)
        for p in people:
            share = 1 / len(people) if t["owner_id"] is None else float(t["owner_id"] == p)
            level, minutes = t["effort"].get(p, (2, 15))
            out[p]["points"] += times * share * level
            out[p]["minutes"] += times * share * minutes
    return out


def always_points(level: int, hours: float | None) -> float:
    """What something constant weighs in a week, on the same scale as the tasks:
    every day counts as a daily task of that colour, and four hours as one task."""
    return level * (7 if hours is None else float(hours) / 4)


def suggest(tasks: list[dict], people: list[int], count: int = 3, always: dict[int, float] | None = None) -> list[dict]:
    """Tasks to hand over so the week gets more even, best first.

    Only from the one with more to the one with less, and never a task that is
    harder for the one who would get it. `always` is the points each carries
    besides the tasks.
    """
    if len(people) != 2:
        return []
    now = {p: v["points"] + (always or {}).get(p, 0) for p, v in load(tasks, people).items()}
    a, b = sorted(people, key=lambda p: -now[p])
    gap = now[a] - now[b]
    by_id = {t["id"]: t for t in tasks}
    out = []
    for t in tasks:
        times = per_week(t, by_id)
        if t["owner_id"] != a or not times:
            continue
        mine, theirs = t["effort"].get(a, (2, 15))[0], t["effort"].get(b, (2, 15))[0]
        after = abs(gap - times * (mine + theirs))
        if theirs <= mine and after < gap - 0.5:
            out.append({"task_id": t["id"], "from": a, "to": b, "easier": theirs < mine, "gap": after})
    return sorted(out, key=lambda s: (not s["easier"], s["gap"]))[:count]


def is_quiet(windows: list[dict], weekday: int, now: time) -> bool:
    """Windows are {"days": [0..6], "from": "HH:MM", "to": "HH:MM"} and may cross midnight."""
    for w in windows:
        start, end = time.fromisoformat(w["from"]), time.fromisoformat(w["to"])
        if start <= end:
            if weekday in w["days"] and start <= now < end:
                return True
        elif (weekday in w["days"] and now >= start) or ((weekday - 1) % 7 in w["days"] and now < end):
            return True
    return False
