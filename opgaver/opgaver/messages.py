"""Messages to the phones, sent by Home Assistant.

They pass through Apple's push service on the way, outside the house, so
nothing about medicine is spelled out in them, and that goes for the kind too:
it is in the tag. The wording never blames.
"""

import threading
import traceback
from datetime import datetime, timedelta

import httpx

from . import config, plan
from .db import pool
from .house import House, settings_of

MORNING_TITLE = "Godmorgen"


def names(titles: list[str]) -> str:
    return titles[0] if len(titles) == 1 else ", ".join(titles[:-1]) + " og " + titles[-1]


def due_messages(h: House) -> list[dict]:
    """What should have been sent by now. Those already sent are sorted out later."""
    h.prepare()
    out = []

    def add(pid, kind, title, message, path="/", quiet=True):
        out.append({"person": pid, "kind": kind, "title": title, "message": message, "path": path, "quiet": quiet})

    def minutes_since(at: str) -> float:
        then = h.now.replace(hour=int(at[:2]), minute=int(at[3:]), second=0, microsecond=0)
        return (h.now - then).total_seconds() / 60

    away = h.away_on(h.today)
    sunday, pause = h.today.weekday() == 6, h.pause()
    for pid, p in h.people.items():
        s = settings_of(p)
        often = s["messages"] == "needed"
        day = h.day_of(pid)
        offers = h.all("SELECT f.id, t.title, q.name, f.occurrence_id, f.turns FROM offer f JOIN task t ON t.id = f.task_id"
                       " JOIN person q ON q.id = f.from_id WHERE f.to_id = %s AND f.accepted IS NULL ORDER BY f.id", pid)

        if 0 <= minutes_since(s["digest"]) < 180:
            todo = [o["title"] for o in day["picks"] if o["status"] == "open"]
            lines = ["I dag: " + names(todo) + "." if todo else "Der er ikke noget særligt på listen i dag."]
            lines += [f"{h.people[a['person']]['name']} er optaget {'i aften' if a['daypart'] == 'aften' else 'i dag'}"
                      f" ({a['label']})." for a in away if a["person"] != pid]
            cover = [o["title"] for o in day["picks"] + day["also"] if o["cover_for"] and o["status"] == "open"]
            if cover:
                lines.append("Derfor har du også: " + names(cover) + ".")
            if offers and not often:
                lines.append(f"{offers[0]['name']} spørger, om du kan tage: " + names([o["title"] for o in offers]) + ".")
            if sunday:
                lines.append("Det er søndag: tag et kig på ugen sammen.")
            add(pid, "digest", "Dagens tre", " ".join(lines), quiet=False)

        m = s["medicine"]
        if m["on"] and not h.medicine_at(pid):
            if 0 <= minutes_since(m["remind"]) < 120:
                add(pid, "morning-1", MORNING_TITLE, "Du har ikke sat flueben ved morgenen endnu.", quiet=False)
            if 0 <= minutes_since(m["again"]) < 120:
                add(pid, "morning-2", MORNING_TITLE, "Der mangler stadig et flueben ved morgenen.", quiet=False)
                if m["tell_other"] and len(h.people) > 1:
                    add(h.other(pid), f"morning-other-{pid}", MORNING_TITLE,
                        f"{p['name']} har ikke sat flueben ved morgenen endnu.", quiet=False)

        if often:
            for o in offers:
                add(pid, f"offer-{o['id']}", f"{o['name']} spørger",
                    (f"Kan du tage: {o['title']}?" if o["occurrence_id"] else
                     f"Skal I skiftes til: {o['title']}?" if o["turns"] else f"Vil du have den fast: {o['title']}?"))
            late = [o["title"] for o in day["picks"] + day["also"]
                    if o["deadline"] and not o["overdue"] and o["status"] == "open"]
            if late and 0 <= minutes_since("16:30") < 240:
                add(pid, "deadline", "Skal nås i dag", names(late) + ".")
            for t in h.all("SELECT o.id, t.title, q.name FROM thanks x JOIN occurrence o ON o.id = x.occurrence_id"
                           " JOIN task t ON t.id = o.task_id JOIN person q ON q.id = x.from_id"
                           " WHERE o.closed_by = %s AND x.created_at > %s", pid, h.now - timedelta(hours=16)):
                add(pid, f"thanks-{t['id']}", f"Tak fra {t['name']}", t["title"])
            if sunday and 0 <= minutes_since("16:00") < 120:
                add(pid, "week", "Ugens kig", "Har I ti minutter sammen til at se på næste uge?", "/#uge")
        if pause and 0 <= minutes_since(s["digest"]) < 180:
            add(pid, "pause", "Skal vi justere?",
                "Det er en uge siden, I begge brugte Opgaver. Kig på det sammen: hvad virkede ikke?", "/#uge")
    return out


def send(person: dict, message: dict) -> None:
    r = httpx.post(f"{config.HA_URL}/api/webhook/{config.HA_WEBHOOK_ID}", timeout=10, json={
        "person": person["key"], "title": message["title"], "message": message["message"],
        "tag": "opgaver-" + message["kind"], "url": config.URL + message["path"],
    })
    r.raise_for_status()


def run(now: datetime | None = None, deliver=send) -> int:
    with pool.connection() as conn:
        h = House(conn, now)
        if not h.people:
            return 0
        waiting, people, day = due_messages(h), h.people, h.today
        clock, weekday = h.now.time().replace(tzinfo=None), h.now.weekday()
        # A pause is mentioned once a week, everything else once a day at most.
        paused = {r["person_id"] for r in h.all("SELECT person_id FROM notice WHERE kind = 'pause' AND day > %s",
                                                day - timedelta(days=7))}
    sent = 0
    for m in waiting:
        pid = m["person"]
        if m["kind"] == "pause" and pid in paused:
            continue
        if m["quiet"] and plan.is_quiet(settings_of(people[pid])["quiet"], weekday, clock):
            continue
        # The row is only kept if the message was delivered.
        try:
            with pool.connection() as conn:
                new = conn.execute("INSERT INTO notice SELECT %s, %s, %s WHERE NOT EXISTS (SELECT 1 FROM notice"
                                   " WHERE person_id = %s AND kind = %s AND (day = %s OR kind ~ '^(offer|thanks)-'))"
                                   " ON CONFLICT DO NOTHING RETURNING 1",
                                   (pid, day, m["kind"], pid, m["kind"], day)).fetchone()
                if new:
                    deliver(people[pid], m)
                    sent += 1
        except httpx.HTTPError as e:
            print(f"message not delivered: {type(e).__name__}", flush=True)
            break  # Home Assistant is away; try again in a minute
    return sent


def loop(stop: threading.Event) -> None:
    while not stop.wait(60):
        try:
            run()
        except Exception:
            traceback.print_exc()
