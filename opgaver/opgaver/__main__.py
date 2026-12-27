"""python -m opgaver serve | import < house.json"""

import json
import sys
from datetime import timedelta

from .db import migrate, pool


def load() -> None:
    """Reads the household from standard input, once, into an empty database."""
    from psycopg.types.json import Jsonb

    from .house import House, check_settings, DEFAULTS

    data = json.load(sys.stdin)
    pool.open(wait=True, timeout=30)
    migrate()
    with pool.connection() as conn:
        if conn.execute("SELECT 1 FROM person LIMIT 1").fetchone():
            sys.exit("There is already a household in the database. Nothing was changed.")
        ids = {}
        for p in data["people"]:
            ids[p["key"]] = conn.execute(
                "INSERT INTO person (key, name, settings) VALUES (%s, %s, %s) RETURNING id",
                (p["key"], p["name"], Jsonb(check_settings(p.get("settings", {}), DEFAULTS)))).fetchone()["id"]
        h = House(conn)
        for key, rows in data.get("away", {}).items():
            h.save_away(ids[key], rows)
        tasks = {}
        for t in data["tasks"]:  # in order: a relay's first leg before the next
            rhythm = dict(t["rhythm"])
            if rhythm["type"] == "after":
                rhythm["task"] = tasks[rhythm["task"]]
            if "start_in" in rhythm:  # days from now, so not everything starts at once
                rhythm["start"] = (h.today + timedelta(days=rhythm.pop("start_in"))).isoformat()
            tid = tasks[t.get("key", t["title"])] = h.save_task(ids[data["people"][0]["key"]], t | {"rhythm": rhythm})
            for key, (level, minutes) in t["effort"].items():
                h.set_effort(ids[key], tid, level, minutes)
            conn.execute("UPDATE task SET owner_id = %s, decided = %s WHERE id = %s",
                         (ids[t["owner"]] if t.get("owner") else None, t.get("decided", True), tid))
        # Again, now that every task has its owner.
        conn.execute("DELETE FROM occurrence")
        for t in h.tasks():
            h.schedule(t)
    pool.close()
    print(f"{len(ids)} people and {len(tasks)} tasks imported.")


if sys.argv[1:] == ["import"]:
    load()
elif sys.argv[1:] == ["serve"]:
    import uvicorn

    uvicorn.run("opgaver.api:app", host="0.0.0.0", port=8000, access_log=False, server_header=False)
else:
    sys.exit(__doc__)
