from datetime import date, timedelta

import pytest

from hjemmet import config, recipes
from hjemmet.home import Invalid, amount_text

MONDAY = date(2027, 1, 4)
DAY = [MONDAY + timedelta(days=i) for i in range(14)]


@pytest.fixture
def home(at):
    return at("2027-01-06 12:00")  # a Wednesday


def titles(home, monday=MONDAY):
    return [d["dinner"] and d["dinner"]["title"] for d in home.week(monday)["days"]]


def items(home):
    return {i["name"]: i for i in home.order(MONDAY)["items"]}


def test_the_week_to_plan(at):
    assert at("2027-01-06 12:00").coming_monday() == MONDAY
    assert at("2027-01-09 23:59").coming_monday() == MONDAY
    assert at("2027-01-10 00:01").coming_monday() == DAY[7]  # a Sunday


def test_a_dinner_by_recipe_by_hand_and_none(home):
    home.set_dinner(DAY[2], recipe="1")
    home.set_dinner(DAY[3], title="  Rester ")
    assert titles(home)[2:4] == ["Prøvesuppe", "Rester"]
    assert home.dinner(DAY[2])["minutes"] == 20
    home.set_dinner(DAY[2], title="Ude")
    assert home.dinner(DAY[2])["recipe"] is None
    home.set_dinner(DAY[2])
    assert titles(home)[2] is None
    with pytest.raises(Invalid):
        home.set_dinner(DAY[2], recipe="999")
    with pytest.raises(Invalid):
        home.set_dinner(date(2030, 1, 1), title="x")


def test_filling_leaves_what_is_there_and_what_is_over(home):
    home.set_dinner(DAY[4], title="Rester")
    home.save_settings({"tags": ["aftensmad"], "weekday_minutes": 0})
    home.set_dinner(DAY[5], title="Ude")
    home.set_dinner(DAY[6], title="Ude")
    home.fill(MONDAY)
    got = titles(home)
    assert got[:2] == [None, None] and got[4:] == ["Rester", "Ude", "Ude"]
    assert got[2] and got[3] and got[2] != got[3]


def test_filling_goes_as_far_as_the_recipes_do(home):
    home.save_settings({"tags": ["kage"]})
    home.fill(MONDAY)
    assert titles(home) == [None, None, "Prøvekage", None, None, None, None]
    home.set_dinner(DAY[2])
    home.save_settings({"tags": [], "avoid": ["Græskar", "Kål", "Linser"]})
    with pytest.raises(Invalid):
        home.fill(MONDAY)


def test_suggestions_keep_to_the_settings(home):
    home.save_settings({"tags": ["aftensmad"], "avoid": ["majs"], "weekday_minutes": 30})
    assert home.settings()["avoid"] == ["Majs"]
    assert {home.suggest(DAY[2])["id"] for _ in range(60)} == {"1", "2"}
    assert {home.suggest(DAY[5])["id"] for _ in range(60)} == {"1", "2", "4"}  # no limit at the weekend


def test_not_the_same_again_too_soon(home):
    home.save_settings({"tags": ["aftensmad"], "weekday_minutes": 30})
    home.set_dinner(DAY[2], recipe="1")
    assert {home.suggest(DAY[9])["id"] for _ in range(30)} == {"2"}
    # With both used lately, the one not in the same week is fine.
    home.set_dinner(DAY[9], recipe="2")
    assert {home.suggest(DAY[10])["id"] for _ in range(30)} == {"1"}
    home.set_dinner(DAY[10], recipe="1")
    with pytest.raises(Invalid):
        home.suggest(DAY[11])


def test_an_unknown_ingredient_is_refused(home):
    with pytest.raises(Invalid):
        home.save_settings({"avoid": ["Mjas"]})


def test_the_list_adds_up(home):
    home.set_dinner(DAY[0], recipe="1")  # already eaten, but still part of the week
    home.set_dinner(DAY[2], recipe="2")
    home.set_dinner(DAY[3], recipe="3")
    home.set_dinner(DAY[4], title="Rester")
    got = items(home)
    assert {n: i["amount"] for n, i in got.items()} == {
        "Hvide bønner": "3 dåse", "Kål": "300 g", "Linser": "1 pose", "Majs": "1"}
    assert got["Linser"]["supplier"] == "bilka" and got["Kål"]["supplier"] == "nemlig"
    assert got["Kål"]["recipes"] == ["Prøvesuppe", "Prøvetærte"]
    o = home.order(MONDAY)
    assert (o["total"], o["no_price"]) == (30, 1)


def test_a_mark_counts_until_the_amount_changes(home):
    home.set_dinner(DAY[2], recipe="1")
    home.mark(MONDAY, "Kål", "200 g", "home")
    home.mark(MONDAY, "Hvide bønner", "1 dåse", "bought")
    assert (items(home)["Kål"]["state"], items(home)["Hvide bønner"]["state"]) == ("home", "bought")
    assert home.order(MONDAY)["total"] == 10
    home.set_dinner(DAY[3], recipe="3")
    assert (items(home)["Kål"]["state"], items(home)["Hvide bønner"]["state"]) == (None, "bought")


def test_always_at_home(home):
    home.set_dinner(DAY[2], recipe="1")
    home.set_always("Kål", True)
    home.set_always("Kål", True)
    assert home.settings()["always"] == ["Kål"] and items(home)["Kål"]["state"] == "always"
    home.set_always("Kål", False)
    assert items(home)["Kål"]["state"] is None


def test_extras_stay_until_bought(at):
    home = at("2027-01-06 12:00")
    home.add_extra(" Lyspærer ")
    x = home.order(MONDAY)["extras"][0]
    assert x["title"] == "Lyspærer" and not x["bought"]
    home.buy_extra(x["id"], True)
    assert home.order(MONDAY)["extras"][0]["bought"]  # still there, so a wrong tap can be undone
    assert at("2027-01-07 12:00").order(MONDAY)["extras"] == []


def test_a_recipe_that_is_gone_is_told(home):
    home.conn.execute("INSERT INTO dinner VALUES (%s, 'gone', 'Forsvundet', NULL)", (DAY[2],))
    o = home.order(MONDAY)
    assert o["lost"] == ["Forsvundet"] and o["items"] == []


def test_a_new_export_gives_new_ids(home):
    home.conn.execute("INSERT INTO dinner VALUES (%s, 'old-id', 'Prøvesuppe', 20)", (DAY[2],))
    assert set(items(home)) == {"Hvide bønner", "Kål"}
    home.save_settings({"tags": ["aftensmad"], "weekday_minutes": 30})
    assert {home.suggest(DAY[3])["id"] for _ in range(30)} == {"2"}


def test_without_recipe_api_the_plan_still_shows(home):
    home.set_dinner(DAY[2], recipe="1")
    recipes.forget()
    config.RECIPES_URL = "http://127.0.0.1:1/mcp"
    assert titles(home)[2] == "Prøvesuppe"
    with pytest.raises(recipes.Unavailable):
        home.order(MONDAY)
    home.set_dinner(DAY[2], title="Rester")
    assert home.order(MONDAY)["items"] == []


def test_amounts():
    assert amount_text([{"qty": 1.5, "unit": "dl"}, {"qty": 2, "unit": None}, {"qty": None, "unit": "g"}]) == "1,5 dl + 2"
