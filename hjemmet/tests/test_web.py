"""The whole way through the browser's door."""

from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from conftest import serve
from hjemmet import api, auth, config
from starlette.testclient import TestClient

ISSUER = "http://127.0.0.1:9000/"
PATHS = ("today", "week", "week/2027-01-06", "recipes", "recipes/1", "order", "order/2027-01-06", "settings")


@pytest.fixture(scope="module", autouse=True)
def provider():
    config.OIDC_ISSUER, config.OIDC_CLIENT_SECRET, config.URL = ISSUER, "test-secret", "http://testserver"
    p = serve([Path(__file__).with_name("fake_oidc.py"), ISSUER], ISSUER + "jwks")
    yield
    p.kill()


def browser():
    # Without the context manager: the test database is already open.
    return TestClient(api.app, headers={"x-hjemmet": "1"}, follow_redirects=False)


@pytest.fixture
def me():
    c = browser()
    back = httpx.get(c.get("/login").headers["location"] + "&sub=sub-1").headers["location"]
    assert c.get(back).headers["location"] == "/?login=ok"
    return c


def test_nothing_without_signing_in():
    c = browser()
    for path in PATHS:
        assert c.get("/api/" + path).status_code == 401, path
    for path in ("day/2027-01-06", "day/2027-01-06/swap", "week/2027-01-04/fill", "order/2027-01-04/mark", "extra", "settings"):
        assert c.post("/api/" + path, json={}).status_code == 401, path
    assert c.get("/healthz").text == "ok" and c.get("/readyz").text == "ok"


def test_sign_in_is_refused_when_tampered_with():
    c = browser()
    back = httpx.get(c.get("/login").headers["location"] + "&sub=sub-1").headers["location"]
    assert browser().get(back).headers["location"] == "/?login=fejl"  # another browser
    assert c.get(back + "x").headers["location"] == "/?login=fejl"    # another state
    q = parse_qs(urlparse(back).query)
    assert c.get("/login/retur", params={"state": q["state"][0], "code": "x"}).headers["location"] == "/?login=fejl"
    assert auth.SESSION not in c.cookies


def test_every_page_answers(me):
    for path in PATHS:
        assert me.get("/api/" + path).status_code == 200, path
    page = me.get("/")
    assert config.VERSION in page.text and "default-src 'none'" in page.headers["content-security-policy"]
    assert me.get("/static/app.js").status_code == 200


def test_signing_out_ends_the_session(me):
    token = me.cookies[auth.SESSION]
    assert me.post("/api/sign-out", json={}).status_code == 200
    again = browser()
    again.cookies.set(auth.SESSION, token)
    assert again.get("/api/today").status_code == 401


def test_other_sites_cannot_post(me):
    assert me.post("/api/extra", json={"title": "x"}, headers={"x-hjemmet": ""}).status_code == 403
    assert me.post("/api/sign-out", headers={"x-hjemmet": ""}).status_code == 403
    assert me.post("/api/extra", content="nonsense").status_code == 400
    assert me.post("/api/extra", json=[1]).status_code == 400
    assert me.post("/api/extra", json={}).status_code == 400
    assert me.post("/api/extra", json={"title": "a\0b"}).status_code == 400
    assert me.post("/api/extra", content="x" * 70000).status_code == 413
    assert me.get("/api/week/nonsense").status_code == 400
    assert me.get("/api/recipes/999").status_code == 409


def test_from_plan_to_list(me):
    week = me.get("/api/week").json()
    day = week["days"][6]["day"]
    plan = me.post(f"/api/day/{day}", json={"recipe": "1"}).json()
    assert plan["days"][6]["dinner"]["title"] == "Prøvesuppe"
    monday = week["monday"]
    order = me.post(f"/api/order/{monday}/mark", json={"name": "Kål", "amount": "200 g", "state": "home"}).json()
    assert {i["name"]: i["state"] for i in order["items"]} == {"Hvide bønner": None, "Kål": "home"}
    order = me.post(f"/api/order/{monday}/always", json={"name": "Kål", "always": True}).json()
    assert order["items"][1]["state"] == "always"
    me.post("/api/extra", json={"title": "Lyspærer"})
    x = me.get(f"/api/order/{monday}").json()["extras"][0]
    me.post(f"/api/extra/{x['id']}", json={"bought": True})
    assert me.get(f"/api/order/{monday}").json()["extras"][0]["bought"]
    assert me.post(f"/api/day/{day}/swap", json={}).json()["days"][6]["dinner"]["recipe"] != "1"
    assert me.post(f"/api/week/{monday}/fill", json={}).status_code in (200, 409)


def test_a_recipe_opens_in_the_recipe_manager(me):
    day = me.get("/api/week").json()["days"][6]["day"]
    link = "https://app.cookbookmanager.com/recipe/{0}"
    soup, stew, pie = (me.post(f"/api/day/{day}", json={"recipe": i}).json()["days"][6]["dinner"] for i in "123")
    assert soup["link"] == link.format(71)   # by photo, though the name is another
    assert soup["app_link"] == "comappcookbook://recipe/71"
    assert stew["link"] == link.format(72)   # by name
    assert pie["link"] is None               # two have that name


def test_settings(me):
    assert me.post("/api/settings", json={"avoid": ["kål"], "weekday_minutes": 30}).json()["settings"]["avoid"] == ["Kål"]
    assert me.post("/api/settings", json={"avoid": ["findes ikke"]}).status_code == 409
    soup = next(r for r in me.get("/api/recipes").json()["recipes"] if r["id"] == "1")
    assert soup["avoid"] == ["Kål"]


def test_recipe_api_away(me):
    from hjemmet import recipes
    recipes.forget()
    config.RECIPES_URL = "http://127.0.0.1:1/mcp"
    assert me.get("/api/recipes").status_code == 503
    assert me.get("/api/today").status_code == 200 and me.get("/api/settings").status_code == 200
