import os
from datetime import datetime

import pytest

os.environ.setdefault("TZ", "Europe/Copenhagen")

from opgaver import config  # noqa: E402
from opgaver.db import migrate, pool  # noqa: E402
from opgaver.house import House  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402


@pytest.fixture(scope="session")
def database():
    pool.open(wait=True, timeout=20)
    migrate()
    migrate()  # a second start changes nothing
    yield pool
    pool.close()


@pytest.fixture
def conn(database):
    with database.connection() as c:
        c.execute("TRUNCATE person, task, day_log, week_review, session, screen RESTART IDENTITY CASCADE")
    with database.connection() as c:
        yield c


class World:
    """Two people, A and B, and a clock."""

    def __init__(self, conn):
        self.conn, self.now = conn, None
        self.a, self.b = (conn.execute("INSERT INTO person (key, name, settings) VALUES (%s, %s, %s) RETURNING id",
                                       (k, k.upper(), Jsonb(s))).fetchone()["id"]
                          for k, s in (("a", {"missed": "ask"}), ("b", {"missed": "offer", "messages": "needed"})))
        self.at("2027-01-04 06:00")  # a Monday in week 1

    def at(self, when: str) -> House:
        self.now = datetime.fromisoformat(when).replace(tzinfo=config.TZ)
        return self.house

    @property
    def house(self) -> House:
        return House(self.conn, self.now)

    def task(self, title, rhythm, owner="a", level=(2, 2), **more) -> int:
        h = self.house
        tid = h.save_task(self.a, {"title": title, "category": "orden", "daypart": "altid", "rhythm": rhythm} | more)
        for p, lv in zip((self.a, self.b), level):
            h.set_effort(p, tid, lv, 10 * lv)
        self.conn.execute("UPDATE task SET owner_id = %s WHERE id = %s",
                          ({"a": self.a, "b": self.b, None: None}[owner], tid))
        self.conn.execute("DELETE FROM occurrence WHERE task_id = %s", (tid,))
        h.schedule(h.task(tid))
        return tid

    def titles(self, pid, part="picks"):
        return [o["title"] for o in self.house.today_for(pid)["mine"][part]]

    def occ(self, title, status="open"):
        return self.conn.execute("SELECT o.* FROM occurrence o JOIN task t ON t.id = o.task_id WHERE title = %s"
                                 " AND status = %s ORDER BY o.id DESC LIMIT 1", (title, status)).fetchone()


@pytest.fixture
def world(conn):
    return World(conn)
