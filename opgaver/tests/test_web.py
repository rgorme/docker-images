"""The whole way through the browser's door: sign-in, permissions, the screen."""

import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from opgaver import api, auth, claude, config

ISSUER = "http://127.0.0.1:9000/"


@pytest.fixture(scope="module", autouse=True)
def provider():
    config.OIDC_ISSUER, config.OIDC_CLIENT_SECRET, config.URL = ISSUER, "test-secret", "http://testserver"
    p = subprocess.Popen([sys.executable, Path(__file__).with_name("fake_oidc.py"), ISSUER])
    for _ in range(100):
        try:
            httpx.get(ISSUER + "jwks")
            break
        except httpx.HTTPError:
            time.sleep(0.05)
    yield
    p.kill()


def browser():
    # Without the context manager: the test database is already open.
    return TestClient(api.app, headers={"x-opgaver": "1"}, follow_redirects=False)


def sign_in(c, sub, **claims):
    to = c.get("/login").headers["location"]
    back = httpx.get(to + "&" + urlencode({"sub": sub} | claims)).headers["location"]
    return c.get(back)


@pytest.fixture
def people(database):
    with database.connection() as c:
        c.execute("TRUNCATE person, task, day_log, week_review, session, screen RESTART IDENTITY CASCADE")
        for k in "ab":
            c.execute("INSERT INTO person (key, name) VALUES (%s, %s)", (k, k.upper()))


@pytest.fixture
def both(people):
    out = []
    for n in (1, 2):
        c = browser()
        assert sign_in(c, f"sub-{n}").headers["location"] == "/?login=ukendt"
        assert c.post("/api/me/claim", json={"id": n}).json()["me"] == n
        out.append(c)
    return out


def test_nothing_without_signing_in(people):
    c = browser()
    for path in ("/api/me", "/api/today", "/api/tasks", "/api/week", "/api/settings", "/api/screen"):
        assert c.get(path).status_code == 401, path
    assert c.post("/api/medicine", json={"marked": True}).status_code == 401
    assert c.get("/healthz").text == "ok" and c.get("/readyz").text == "ok"


def test_sign_in_is_refused_when_tampered_with(people):
    c = browser()
    to = c.get("/login").headers["location"]
    back = httpx.get(to + "&sub=sub-1").headers["location"]
    assert browser().get(back).headers["location"] == "/?login=fejl"           # another browser
    assert c.get(back + "x").headers["location"] == "/?login=fejl"             # another state
    q = parse_qs(urlparse(back).query)
    assert c.get("/login/retur", params={"state": q["state"][0], "code": "x"}).headers["location"] == "/?login=fejl"
    assert auth.SESSION not in c.cookies


def test_a_person_can_only_be_claimed_once(both):
    c = browser()
    sign_in(c, "sub-3")
    assert c.get("/api/me").json()["me"] is None
    assert c.get("/api/today").status_code == 403
    assert c.post("/api/me/claim", json={"id": 1}).status_code == 409


@pytest.fixture
def named(people, database):
    with database.connection() as c:
        c.execute("UPDATE person SET key = 'soeren', name = 'Søren' WHERE key = 'a'")
        c.execute("UPDATE person SET key = 'bo', name = 'Bo' WHERE key = 'b'")


@pytest.mark.parametrize("claims, person", [
    ({"name": "Søren"}, 1),
    ({"name": "søren Test Testesen", "preferred_username": "st"}, 1),
    ({"name": "", "preferred_username": "BO"}, 2),
    ({"name": "Sørensen"}, None),
    ({"name": "Test Bo"}, None),
    ({"name": "Søren", "preferred_username": "bo"}, None),   # points to both
    ({}, None),
])
def test_the_name_from_the_sign_in_says_who_it_is(named, claims, person):
    c = browser()
    assert sign_in(c, "sub-1", **claims).headers["location"] == ("/" if person else "/?login=ukendt")
    assert c.get("/api/me").json()["me"] == person


def test_a_name_does_not_take_over_a_person(named):
    first, other = browser(), browser()
    sign_in(first, "sub-1", name="Bo")
    sign_in(other, "sub-2", name="Bo")
    assert other.get("/api/me").json()["me"] is None
    sign_in(first, "sub-1", name="Søren")   # a new name later does not make them someone else
    assert first.get("/api/me").json()["me"] == 2


def test_signing_in_before_the_import_does_no_harm(database, people):
    with database.connection() as c:
        c.execute("TRUNCATE person CASCADE")
    b = browser()
    sign_in(b, "sub-1", name="A")
    assert b.get("/api/me").json() == {"me": None, "people": [], "settings": None}
    with database.connection() as c:
        assert not c.execute("SELECT 1 FROM person").fetchone()
        c.execute("INSERT INTO person (key, name) VALUES ('a', 'A')")
    sign_in(b, "sub-1", name="A")
    assert b.get("/api/me").json()["me"]


def test_other_sites_cannot_post(both):
    a = both[0]
    assert a.post("/api/medicine", json={"marked": True}, headers={"x-opgaver": ""}).status_code == 403
    assert a.post("/api/medicine", content="nonsense").status_code == 400
    assert a.post("/api/medicine", json=[1]).status_code == 400
    assert a.post("/api/medicine", content="x" * 70000).status_code == 413
    assert a.post("/api/medicine", content=(b"x" * 1000 for _ in range(70))).status_code == 413  # no length given


def test_each_owns_their_colour_and_settings(both):
    a, b = both
    new = {"title": "<b>t</b>", "category": "mad", "daypart": "aften", "rhythm": {"type": "need"}, "level": 1, "minutes": 5}
    tid = a.post("/api/tasks", json=new).json()["id"]
    b.post(f"/api/tasks/{tid}/effort", json={"level": 3, "minutes": 50})
    t = a.get("/api/tasks").json()["tasks"][0]
    assert t["effort"] == {"1": [1, 5], "2": [3, 50]} and t["title"] == "<b>t</b>"
    a.post("/api/settings", json={"settings": {"digest": "06:15"}})
    assert b.get("/api/settings").json()["settings"]["digest"] == "07:00"
    assert a.post(f"/api/tasks/{tid}/effort", json={"level": 9, "minutes": 5}).status_code == 409
    assert a.post("/api/tasks", json={"title": "x"}).status_code == 409
    assert a.post("/api/occurrence/999/done", json={}).status_code == 409


def test_every_page_answers(both):
    a = both[0]
    a.post("/api/tasks", json={"title": "t", "category": "mad", "daypart": "aften", "level": 1, "minutes": 5,
                               "rhythm": {"type": "interval", "days": 7}})
    for path in ("me", "today", "view", "tasks", "week", "settings"):
        assert a.get("/api/" + path).status_code == 200, path
    oid = a.get("/api/today").json()["mine"]["picks"][0]["id"]
    for action, body in (("start", {}), ("offer", {}), ("take", {}), ("later", {"days": 1}), ("done", {}), ("reopen", {})):
        assert a.post(f"/api/occurrence/{oid}/{action}", json=body).status_code == 200, action


def test_changing_the_time_of_the_morning_medicine(both):
    a = both[0]
    assert a.post("/api/medicine", json={"at": "00:00"}).status_code == 409
    a.post("/api/medicine", json={"marked": True})
    assert a.post("/api/medicine", json={"at": "00:00"}).json()["medicine"]["at"] == "00.00"


def test_only_the_owner_sees_a_private_name(both):
    a, b = both
    secret = a.post("/api/always", json={"label": "hemmeligt", "level": 2, "hours": None}).json()["always"][0]
    assert "hemmeligt" in a.get("/api/week").text and "hemmeligt" in a.get("/api/settings").text
    for path in ("/api/week", "/api/settings", "/api/today", "/api/always"):
        assert "hemmeligt" not in b.get(path).text, path
    assert b.post(f"/api/always/{secret['id']}", json={"label": "x", "level": 1, "hours": 1}).status_code == 409
    assert b.post(f"/api/always/{secret['id']}/remove", json={}).json() == {"always": []}
    assert a.post(f"/api/always/{secret['id']}/remove", json={}).json() == {"always": []}


def test_changing_when_it_was_done(both):
    a = both[0]
    a.post("/api/tasks", json={"title": "t", "category": "orden", "daypart": "altid", "rhythm": {"type": "interval", "days": 7}})
    oid = a.get("/api/today").json()["mine"]["picks"][0]["id"]
    a.post(f"/api/occurrence/{oid}/done", json={})
    day = a.post(f"/api/occurrence/{oid}/time", json={"yesterday": True, "at": "20:15"}).json()
    assert day["yesterday"][0]["closed_at"] == "20.15" and not day["done"]
    assert a.post(f"/api/occurrence/{oid}/time", json={"yesterday": False, "at": "later"}).status_code == 409
    assert a.post(f"/api/occurrence/{oid}/time", json={"at": "08:00"}).status_code == 400


def test_pairing_a_screen(both):
    a, screen = both[0], browser()
    code = screen.post("/api/screen/pair").json()["code"]
    assert screen.post("/api/screen/pair").json() == {"approved": False, "code": code}
    assert screen.get("/api/screen").status_code == 401
    assert a.post("/api/screens", json={"code": "000000" if code != "000000" else "1"}).status_code == 409
    found = a.post("/api/screens", json={"code": code, "name": "Køleskab"}).json()["screens"]
    assert screen.post("/api/screen/pair").json()["approved"]
    assert [p["name"] for p in screen.get("/api/screen").json()["people"]] == ["A", "B"]
    assert screen.get("/api/today").status_code == 401  # a screen is not a person
    assert screen.post("/api/screen/medicine", json={"person": 1, "action": "mark"}).status_code == 409  # not on
    a.post("/api/settings", json={"settings": {"medicine": {"on": True, "share": "missing"}}})
    seen = screen.post("/api/screen/medicine", json={"person": 1, "action": "mark"}).json()
    assert seen["shown"]["at"] and seen["people"][0]["medicine"] == {"state": "private"}
    a.post("/api/settings", json={"settings": {"medicine": {"share": "never"}}})  # anyone can tap a screen
    assert screen.get("/api/screen").json()["people"][0]["medicine"] is None
    assert screen.post("/api/screen/medicine", json={"person": 1, "action": "show"}).status_code == 409
    a.post(f"/api/screens/{found[0]['id']}/remove", json={})
    assert screen.get("/api/screen").status_code == 401


def test_headers(both, monkeypatch):
    monkeypatch.setattr(config, "FRAME_ANCESTORS", "https://ha.example")
    c = browser()
    assert "frame-ancestors 'none'" in c.get("/").headers["content-security-policy"]
    assert "frame-ancestors https://ha.example" in c.get("/skaerm").headers["content-security-policy"]
    assert c.get("/healthz").headers["x-content-type-options"] == "nosniff"
    assert both[0].get("/api/me").headers["cache-control"] == "no-store"


def test_the_page_shows_its_version():
    page = browser().get("/")
    assert f"Version {config.VERSION}<" in page.text and page.headers["content-type"].startswith("text/html")


def test_signing_out_here_leaves_the_other_devices(both):
    a, phone = both[0], browser()
    sign_in(phone, "sub-1")
    assert a.post("/api/sign-out", headers={"x-opgaver": ""}).status_code == 403
    token = a.cookies[auth.SESSION]
    assert a.post("/api/sign-out", json={}).status_code == 200
    assert auth.SESSION not in a.cookies
    a.cookies.set(auth.SESSION, token)
    assert a.get("/api/me").status_code == 401
    assert phone.get("/api/me").json()["me"] == 1


def test_signing_out_everywhere(both):
    a = both[0]
    assert a.post("/api/me/sign-out", json={}).status_code == 200
    assert a.get("/api/me").status_code == 401


TOKEN = "t" * 32


@pytest.fixture
def mcp(both, monkeypatch):
    """call(tool, arguments) as person b, on a server of its own."""
    monkeypatch.setattr(config, "MCP_TOKENS", {"b": TOKEN})
    door = claude.Door()
    headers = {"authorization": "Bearer " + TOKEN, "accept": "application/json, text/event-stream"}
    with TestClient(Starlette(routes=[Route("/mcp", door)], lifespan=lambda _: door.open()), headers=headers) as c:
        def call(name, arguments=None, method="tools/call"):
            r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method,
                                     "params": {"name": name, "arguments": arguments or {}} if name else {}})
            assert r.status_code == 200, r.text
            result = r.json()["result"]
            return json.loads(result["content"][0]["text"]) if name else result
        call.client = c
        yield call


def test_claude_needs_a_token(both, monkeypatch):
    monkeypatch.setattr(config, "MCP_TOKENS", {"b": TOKEN})
    c = both[0]  # signed in, which does not count here
    for header in ("", "Bearer", "Bearer ", "Bearer x", "Basic " + TOKEN, "Bearer " + TOKEN + "x"):
        assert c.post("/mcp", json={}, headers={"authorization": header}).status_code == 401, header
    assert c.get("/mcp", headers={"authorization": "Bearer " + TOKEN}).status_code == 405
    monkeypatch.setattr(config, "MCP_TOKENS", {})
    assert c.post("/mcp", json={}, headers={"authorization": "Bearer "}).status_code == 401


def test_claude_can_only_read(mcp):
    found = mcp(None, method="tools/list")["tools"]
    assert {t["name"] for t in found} == {"today", "week", "tasks"}
    assert all(t["annotations"]["readOnlyHint"] for t in found)


def test_claude_sees_the_house_but_no_medicine(both, mcp):
    a, b = both
    for c in both:
        c.post("/api/settings", json={"settings": {"medicine": {"on": True, "share": "always"}}})
        c.post("/api/medicine", json={"marked": True})
    b.post("/api/today/low", json={"low": True})
    b.post("/api/always", json={"label": "carried", "level": 3, "hours": None, "shared": True})
    b.post("/api/settings", json={"away": [{"weekday": d, "weeks": "all", "daypart": "aften", "label": "kor"} for d in range(7)]})
    first = a.post("/api/tasks", json={"title": "vaske", "category": "toej", "daypart": "altid", "tags": ["maskine"],
                                       "rhythm": {"type": "interval", "days": 7}, "level": 1, "minutes": 5}).json()["id"]
    a.post("/api/tasks", json={"title": "folde", "category": "toej", "daypart": "altid", "level": 3, "minutes": 20,
                               "rhythm": {"type": "after", "task": first}})
    a.post(f"/api/tasks/{first}/owner", json={"owner": 1})
    oid = next(o["id"] for o in a.post(f"/api/tasks/{first}/today", json={}).json()["mine"]["picks"])
    a.post(f"/api/occurrence/{oid}/done", json={})

    day, week, tasks = mcp("today"), mcp("week"), mcp("tasks")
    assert day["you"] == "B" and list(day["people"]) == ["B", "A"] and day["away"][0]["what"] == "kor"
    done = day["people"]["A"]["focus"][0]
    assert (done["title"], done["status"], done["done_by"]) == ("vaske", "done", "A")
    assert week["done_this_week"]["A"] == {"count": 1, "points": 1} and len(week["looking_ahead"]["away"]) == 7
    by_title = {t["title"]: t for t in tasks["tasks"]}
    assert by_title["vaske"]["owner"] == "A" and by_title["vaske"]["effort"]["A"] == {"effort": "let", "minutes": 5}
    assert by_title["folde"]["how_often"] == "efter: vaske"
    assert [t["title"] for t in mcp("tasks", {"search": "MASKINE"})["tasks"]] == ["vaske"]
    for answer in (day, week, tasks):
        text = json.dumps(answer).lower()
        assert "medic" not in text and "carried" not in text and '"low"' not in text and "marked" not in text


def test_asking_claude_does_not_count_as_opening_the_app(mcp, database):
    with database.connection() as c:
        c.execute("UPDATE person SET last_seen = '2020-01-01'")
    mcp("today")
    with database.connection() as c:
        assert c.execute("SELECT count(*) AS n FROM person WHERE last_seen > '2020-01-02'").fetchone()["n"] == 0
