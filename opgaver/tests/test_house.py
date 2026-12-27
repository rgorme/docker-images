import pytest

from opgaver import messages
from opgaver.house import check_settings, settings_of
from opgaver.plan import Invalid
from psycopg.types.json import Jsonb

DAILY = {"type": "weekdays", "days": [0, 1, 2, 3, 4, 5, 6]}
WEEKLY = {"type": "weekdays", "days": [0]}
NEED = {"type": "need"}


def every(n):
    return {"type": "interval", "days": n}


def setting(w, pid, **new):
    old = settings_of(w.house.people[pid])
    w.conn.execute("UPDATE person SET settings = %s WHERE id = %s", (Jsonb(check_settings(new, old)), pid))


def test_three_a_day_that_stay_put(world):
    for i in range(5):
        world.task(f"t{i}", every(7))
    world.task("avis", DAILY)
    first = world.titles(world.a)
    assert len(first) == 3 and "avis" not in first
    assert world.titles(world.a, "also") == ["avis"]
    world.task("ny", every(7))
    assert world.titles(world.a) == first
    assert world.titles(world.b) == []


def test_done_and_undone(world):
    world.task("t", every(7))
    world.house.prepare()
    oid = world.occ("t")["id"]
    world.house.complete(world.b, oid)  # the other may help
    day = world.house.today_for(world.a)
    assert day["mine"]["all_done"] and day["done"][0]["closed_by"] == world.b
    with pytest.raises(Invalid):
        world.house.complete(world.a, oid)
    world.house.reopen(oid)
    assert not world.house.today_for(world.a)["mine"]["all_done"]
    world.house.complete(world.a, oid)
    world.at("2027-01-05 08:00")
    with pytest.raises(Invalid):
        world.house.reopen(oid)
    assert world.titles(world.a) == []
    world.at("2027-01-11 08:00")
    assert world.titles(world.a) == ["t"]


def test_the_house_is_not_in_order_while_a_routine_is_left(world):
    for i in range(3):
        world.task(f"t{i}", every(7))
    world.task("aftensmad", DAILY)
    world.house.prepare()
    for i in range(3):
        world.house.complete(world.a, world.occ(f"t{i}")["id"])
    day = world.house.today_for(world.b)
    assert day["others"][world.a]["all_done"] and not day["house_done"]
    world.house.complete(world.a, world.occ("aftensmad")["id"])
    assert world.house.today_for(world.b)["house_done"]


def test_a_done_routine_stays_in_sight(world):
    for i in range(3):
        world.task(f"t{i}", every(7))
    world.task("aftensmad", DAILY)
    world.house.prepare()
    world.house.complete(world.b, world.occ("aftensmad")["id"])
    day = world.house.today_for(world.a)["mine"]
    assert [(o["title"], o["status"]) for o in day["also"]] == [("aftensmad", "done")] and day["also_done"]
    world.at("2027-01-05 08:00")
    day = world.house.today_for(world.a)["mine"]
    assert [o["status"] for o in day["picks"] + day["also"] if o["title"] == "aftensmad"] == ["open"]


def test_the_relay_goes_on_to_the_next(world):
    wash = world.task("vaske", NEED)
    world.task("lægge på plads", {"type": "after", "task": wash}, owner="b")
    world.house.add_to_today(world.a, wash)
    assert world.titles(world.b, "also") == []
    oid = world.occ("vaske")["id"]
    world.house.complete(world.a, oid)
    assert world.titles(world.b, "also") == ["lægge på plads"]
    world.house.reopen(oid)
    assert world.titles(world.b, "also") == []


def test_a_relay_cannot_go_in_circles(world):
    one = world.task("en", NEED)
    two = world.task("to", {"type": "after", "task": one})
    with pytest.raises(Invalid):
        world.house.save_task(world.a, {"title": "en", "category": "orden", "daypart": "altid",
                                        "rhythm": {"type": "after", "task": two}}, one)
    with pytest.raises(Invalid):
        world.house.archive(one)


def test_missed_routines_vanish_quietly(world):
    world.task("avis", DAILY)
    assert world.titles(world.a) == ["avis"]
    world.at("2027-01-05 08:00")
    day = world.house.today_for(world.a)
    assert day["ask"] is None and [o["title"] for o in day["mine"]["picks"]] == ["avis"]
    n = world.conn.execute("SELECT status, count(*) AS n FROM occurrence GROUP BY 1 ORDER BY 1").fetchall()
    assert {r["status"]: r["n"] for r in n} == {"expired": 1, "open": 1}


def test_one_question_a_day_and_only_about_what_was_shown(world):
    for i in range(5):
        world.task(f"t{i}", every(7))
    shown = world.titles(world.a)
    world.at("2027-01-05 08:00")
    day = world.house.today_for(world.a)
    assert day["ask"]["title"] in shown
    assert world.conn.execute("SELECT count(*) AS n FROM occurrence WHERE ask").fetchone()["n"] == 1
    assert len(day["mine"]["picks"]) == 3
    world.house.answer(world.a, day["ask"]["id"], "overskud", False)
    assert world.house.today_for(world.a)["ask"] is None


def test_no_question_after_a_low_day(world):
    world.task("t", every(7))
    world.house.set_low(world.a, True)
    world.at("2027-01-05 08:00")
    assert world.house.today_for(world.a)["ask"] is None


def test_the_other_is_asked_when_that_is_the_choice(world):
    world.task("t", every(7), owner="b")
    assert world.titles(world.b) == ["t"]
    world.at("2027-01-05 08:00")
    day = world.house.today_for(world.a)
    assert [f["title"] for f in day["offers"]] == ["t"] and world.titles(world.b) == []
    world.house.reply(world.a, day["offers"][0]["id"], True)
    assert world.titles(world.a) == ["t"]
    with pytest.raises(Invalid):
        world.house.reply(world.a, day["offers"][0]["id"], False)


def test_an_unanswered_offer_goes_back_and_is_not_repeated(world):
    world.task("t", every(7), owner="b")
    world.house.prepare()
    world.at("2027-01-05 08:00")
    world.house.prepare()
    world.at("2027-01-06 08:00")
    assert world.house.today_for(world.a)["offers"] == []
    assert world.titles(world.b) == ["t"]


def test_the_other_covers_when_one_is_away(world):
    world.house.save_away(world.b, [{"weekday": 5, "weeks": "odd", "daypart": "formiddag", "label": "kor"}])
    world.task("avis", DAILY, owner="b", daypart="formiddag")
    world.task("te", DAILY, owner="b", daypart="aften")
    world.at("2027-01-16 08:00")  # week 2
    assert set(world.titles(world.b)) == {"avis", "te"}
    world.at("2027-01-23 08:00")  # week 3
    assert world.titles(world.b) == ["te"] and world.titles(world.a) == ["avis"]
    assert world.house.today_for(world.a)["mine"]["picks"][0]["cover_for"] == world.b
    world.at("2027-01-24 08:00")
    assert set(world.titles(world.b)) == {"avis", "te"}


def test_taking_turns(world):
    world.task("opvask", DAILY, owner=None, level=(1, 2))
    who = []
    for day in (4, 5, 6):
        world.at(f"2027-01-0{day} 08:00")
        world.house.prepare()
        who.append(world.occ("opvask")["owner_id"])
    assert who == [world.a, world.b, world.a]


def test_a_task_is_never_handed_over_without_a_yes(world):
    tid = world.task("t", every(7))
    assert world.house.set_owner(world.a, tid, world.b, False) == "asked"
    assert world.house.task(tid)["owner_id"] == world.a
    f = world.house.today_for(world.b)["offers"][0]
    assert f["occurrence_id"] is None
    world.house.reply(world.b, f["id"], True)
    assert world.house.task(tid)["owner_id"] == world.b
    assert world.house.set_owner(world.a, tid, world.a, False) == "set"  # taking one is free
    assert world.house.set_owner(world.a, tid, None, True) == "set"      # agreed at the weekly look


def test_medicine_is_shared_as_each_person_chose(world):
    setting(world, world.a, medicine={"on": True, "share": "always", "remind": "07:00"})
    setting(world, world.b, medicine={"on": True, "share": "missing", "remind": "07:00"})
    seen = lambda pid: world.house.today_for(pid)["medicine_others"]
    world.at("2027-01-04 06:30")
    assert seen(world.a) == {} and seen(world.b) == {}
    world.at("2027-01-04 07:12")
    assert seen(world.a) == {world.b: {"state": "missing"}}
    world.house.mark_medicine(world.a, True)
    world.house.mark_medicine(world.b, True)
    world.at("2027-01-04 09:00")
    world.house.mark_medicine(world.b, True)  # a second tap keeps the first time
    assert world.house.medicine_at(world.b) == "07.12"
    assert seen(world.a) == {} and seen(world.b) == {world.a: {"state": "marked", "at": "07.12"}}
    on_screen = {p["id"]: p["medicine"] for p in world.house.screen()["people"]}
    assert on_screen == {world.a: {"state": "marked", "at": "07.12"}, world.b: {"state": "private"}}
    setting(world, world.b, medicine={"share": "never"})
    world.house.mark_medicine(world.b, False)
    assert seen(world.a) == {}
    world.at("2027-01-05 05:00")
    assert world.house.medicine_at(world.a) is None
    world.at("2027-01-20 05:00")
    world.house.prepare()
    assert world.conn.execute("SELECT count(*) AS n FROM medicine").fetchone()["n"] == 0


def kinds(world, pid=None):
    return sorted(m["kind"] for m in messages.due_messages(world.house) if pid in (None, m["person"]))


def test_messages(world):
    world.task("skrald", WEEKLY, owner="b", deadline=True)
    setting(world, world.a, medicine={"on": True, "remind": "06:30", "again": "07:15", "tell_other": True})
    setting(world, world.b, medicine={"on": True, "remind": "06:30", "again": "07:15", "tell_other": False})
    world.at("2027-01-04 06:35")
    assert kinds(world) == ["morning-1", "morning-1"]
    world.at("2027-01-04 07:20")
    assert kinds(world, world.a) == ["digest", "morning-1", "morning-2"]  # nothing about b
    assert kinds(world, world.b) == ["digest", "morning-1", "morning-2", f"morning-other-{world.a}"]
    leaves = " ".join(m["title"] + m["message"] + m["kind"] for m in messages.due_messages(world.house))
    assert "medicin" not in leaves.lower()  # the kind is in the tag
    world.house.mark_medicine(world.a, True)
    world.house.mark_medicine(world.b, True)
    assert kinds(world) == ["digest", "digest"]
    world.at("2027-01-04 16:45")
    assert kinds(world) == ["deadline"]
    world.house.complete(world.b, world.occ("skrald")["id"])
    world.house.thank(world.a, world.occ("skrald", "done")["id"])
    assert [k.split("-")[0] for k in kinds(world)] == ["thanks"]


def test_the_pause_never_says_who(world):
    world.conn.execute("UPDATE person SET last_seen = %s WHERE id = %s", (world.now, world.b))
    world.at("2027-01-13 07:05")
    found = [m for m in messages.due_messages(world.house) if m["kind"] == "pause"]
    assert {m["person"] for m in found} == {world.a, world.b}
    assert found[0]["message"] == found[1]["message"]


def test_the_week(world):
    world.task("a", DAILY, owner="a", level=(1, 1))
    world.task("b", DAILY, owner="b", level=(1, 3))
    world.task("c", DAILY, owner="b", level=(3, 3))
    world.house.save_review(1, "note")
    w = world.house.week()
    assert w["review"] == {"discussions": 1, "note": "note"} and w["history"][-1] == {"week": 1, "discussions": 1}
    assert [s["easier"] for s in w["suggestions"]] == [True, False]
    world.at("2027-01-10 10:00")
    assert world.house.week()["ahead"]["week"] == 2


def test_low_day_keeps_what_is_started(world):
    for i in range(3):
        world.task(f"t{i}", every(7))
    assert set(world.titles(world.a)) == {"t0", "t1", "t2"}
    for i in (3, 4):
        world.task(f"t{i}", every(7), level=(1, 1))
    world.house.start(world.occ("t0")["id"])
    world.house.set_low(world.a, True)
    assert set(world.titles(world.a)) == {"t0", "t3", "t4"}


def test_settings_reject_nonsense(world):
    with pytest.raises(Invalid):
        setting(world, world.a, digest="25:00")
    setting(world, world.a, missed="noget andet", view="stien")
    s = settings_of(world.house.people[world.a])
    assert s["missed"] == "ask" and s["view"] == "stien"


def test_a_message_is_sent_once_and_waits_for_quiet_hours(database):
    from datetime import datetime

    import httpx

    from opgaver import config

    with database.connection() as c:
        c.execute("TRUNCATE person, task, day_log RESTART IDENTITY CASCADE")
        for k in "ab":
            c.execute("INSERT INTO person (key, name, settings) VALUES (%s, %s, %s)", (k, k, Jsonb(
                {"messages": "needed", "quiet": [{"days": [0], "from": "08:00", "to": "12:00"}]})))

    def at(clock):
        return datetime.fromisoformat("2027-01-04 " + clock).replace(tzinfo=config.TZ)

    sent = []

    def deliver(person, message):
        sent.append((person["key"], message["kind"].split("-")[0]))

    def broken(person, message):
        raise httpx.ConnectError("away")

    assert messages.run(at("07:01"), broken) == 0     # Home Assistant is away, so nothing is lost
    assert messages.run(at("07:02"), deliver) == 2 and messages.run(at("07:03"), deliver) == 0
    with database.connection() as c:
        from opgaver.house import House
        h = House(c, at("09:00"))
        tid = h.save_task(1, {"title": "t", "category": "mad", "daypart": "altid", "rhythm": {"type": "need"}})
        h.add_to_today(1, tid)
        h.offer(1, h.occ(1))
    assert messages.run(at("09:01"), deliver) == 0    # b wants peace until noon
    assert messages.run(at("12:00"), deliver) == 1 and messages.run(at("12:01"), deliver) == 0
    assert sent == [("a", "digest"), ("b", "digest"), ("b", "offer")]


# -- what falls between two chairs --------------------------------------------

def test_done_late_does_not_cancel_the_next_one(world):
    world.task("skrald", WEEKLY)
    world.house.prepare()
    world.at("2027-01-10 18:00")  # Sunday, six days late
    world.house.prepare()
    world.house.complete(world.a, world.occ("skrald")["id"])
    world.at("2027-01-11 08:00")
    assert world.titles(world.a) == ["skrald"]


def test_done_the_evening_before_covers_the_day(world):
    tid = world.task("skrald", WEEKLY)
    world.house.prepare()
    world.house.complete(world.a, world.occ("skrald")["id"])
    world.at("2027-01-10 18:00")
    world.house.add_to_today(world.a, tid)
    world.house.complete(world.a, world.occ("skrald")["id"])
    world.at("2027-01-11 08:00")
    assert world.titles(world.a) == []
    world.at("2027-01-18 08:00")
    assert world.titles(world.a) == ["skrald"]


def test_asking_the_other_answers_the_question(world):
    world.task("t", every(7))
    world.house.prepare()
    world.at("2027-01-05 08:00")
    oid = world.house.today_for(world.a)["ask"]["id"]
    world.house.offer(world.a, world.house.occ(oid))
    assert world.house.today_for(world.a)["ask"] is None


def test_a_no_puts_the_task_back_in_sight(world):
    world.task("t", every(7))
    world.house.prepare()
    world.house.offer(world.a, world.house.occ(world.occ("t")["id"]))
    assert world.titles(world.a) == []
    world.house.reply(world.b, world.house.today_for(world.b)["offers"][0]["id"], False)
    assert world.titles(world.a) == ["t"]


def test_a_deadline_stays_in_sight_until_the_other_says_yes(world):
    world.task("skrald", WEEKLY, deadline=True)
    world.house.prepare()
    world.house.offer(world.a, world.house.occ(world.occ("skrald")["id"]))
    assert world.titles(world.a, "also") == ["skrald"]
    world.house.reply(world.b, world.house.today_for(world.b)["offers"][0]["id"], True)
    assert world.titles(world.a, "also") == [] and world.titles(world.b) == ["skrald"]


def test_a_question_goes_away_with_the_task(world):
    tid = world.task("t", every(7), owner="a")
    setting(world, world.b, messages="needed")
    world.house.prepare()
    oid = world.occ("t")["id"]
    world.house.offer(world.a, world.house.occ(oid))
    world.house.skip(world.a, oid)
    assert world.house.today_for(world.b)["offers"] == []
    world.house.set_owner(world.a, tid, world.b, False)
    world.house.archive(tid)
    assert not [k for k in kinds(world, world.b) if k.startswith("offer")]


def test_a_task_given_for_good_moves_now(world):
    for i in range(4):
        world.task(f"t{i}", every(7))
    world.house.prepare()
    waiting = next(f"t{i}" for i in range(4) if f"t{i}" not in world.titles(world.a))
    tid = world.occ(waiting)["task_id"]
    world.house.set_owner(world.a, tid, world.b, False)
    world.house.reply(world.b, world.house.today_for(world.b)["offers"][0]["id"], True)
    assert world.occ(waiting)["owner_id"] == world.b


def test_taking_a_task_answers_the_question_about_it(world):
    tid = world.task("t", every(7))
    world.house.set_owner(world.a, tid, world.b, False)
    world.house.set_owner(world.b, tid, world.b, False)
    assert world.house.today_for(world.b)["offers"] == []


def test_a_stand_in_has_it_for_that_day_only(world):
    world.house.save_away(world.b, [{"weekday": 0, "weeks": "all", "daypart": "aften", "label": "kor"}])
    world.at("2027-01-04 06:00")
    world.task("te", WEEKLY, owner="b", daypart="aften")
    assert world.titles(world.a) == ["te"]
    world.at("2027-01-05 08:00")
    day = world.house.today_for(world.a)
    assert day["ask"] is None and world.titles(world.a) == []
    assert world.titles(world.b) == ["te"]


def test_a_new_date_moves_the_task(world):
    def save(tid, day):
        world.house.save_task(world.a, {"title": "syn", "category": "ude", "daypart": "altid",
                                        "rhythm": {"type": "once", "date": day}}, tid)

    tid = world.task("syn", {"type": "once", "date": "2027-01-04"})
    assert world.titles(world.a) == ["syn"]
    save(tid, "2027-01-08")
    assert world.titles(world.a) == []
    world.at("2027-01-07 08:00")  # a day early
    world.house.add_to_today(world.a, tid)
    world.house.complete(world.a, world.occ("syn")["id"])
    world.at("2027-01-09 08:00")
    assert world.titles(world.a) == []
    save(tid, "2027-01-20")  # and again next time
    world.at("2027-01-20 08:00")
    assert world.titles(world.a) == ["syn"]


def test_a_new_task_fills_an_empty_day(world):
    world.house.prepare()
    new = {"title": "ny", "category": "orden", "daypart": "altid", "rhythm": every(7)}
    world.house.save_task(world.a, new)
    assert world.titles(world.a) == ["ny"]
    for i in range(3):
        world.house.save_task(world.a, new | {"title": f"t{i}"})
    assert len(world.titles(world.a)) == 3


def test_a_low_day_is_nobody_elses_business(world):
    world.house.set_low(world.a, True)
    assert "low" not in world.house.today_for(world.b)["others"][world.a]
    assert all("low" not in p for p in world.house.screen()["people"])


def test_the_app_is_in_use_when_only_the_screen_is(world):
    world.conn.execute("UPDATE person SET last_seen = %s", (world.now,))
    tid = world.task("t", every(7))
    world.at("2027-01-12 08:00")
    assert world.house.pause()
    for pid in (world.a, world.b):
        world.house.add_to_today(pid, tid)
        world.house.complete(pid, world.occ("t")["id"])
    assert not world.house.pause()


def test_a_deadline_that_has_passed_is_not_today(world):
    world.task("skrald", WEEKLY, owner="b", deadline=True)
    world.at("2027-01-04 16:45")
    assert kinds(world, world.b) == ["deadline"]
    world.at("2027-01-05 16:45")
    world.house.prepare()
    world.house.set_low(world.b, False)
    assert kinds(world, world.b) == []


def test_the_message_says_what_is_asked(world):
    tid = world.task("t", every(7))
    world.house.set_owner(world.a, tid, world.b, False)
    assert [m["message"] for m in messages.due_messages(world.house) if m["kind"].startswith("offer")] == [
        "Vil du have den fast: t?"]


def test_when_it_was_done_can_be_changed(world):
    world.task("t", every(3))
    world.house.prepare()
    oid = world.occ("t")["id"]
    h = world.at("2027-01-04 14:00")
    with pytest.raises(Invalid):
        h.done_at(oid, False, "13:00")  # not done yet
    h.complete(world.a, oid)
    h.done_at(oid, False, "09:15")
    assert h.today_for(world.a)["done"][0]["closed_at"] == "09.15"
    for wrong in ("14:01", "x", None):
        with pytest.raises(Invalid):
            h.done_at(oid, False, wrong)
    h.done_at(oid, True, "20:30")
    day = h.today_for(world.b)
    assert not day["done"] and day["yesterday"][0]["closed_at"] == "20.30"
    assert world.at("2027-01-05 08:00").today_for(world.a)["yesterday"] == []
    with pytest.raises(Invalid):
        world.house.done_at(oid, False, "07:00")  # too long ago
    assert world.titles(world.a) == []
    world.at("2027-01-06 08:00")  # three days after it was done, not after the tick
    assert world.titles(world.a) == ["t"]


def test_ticked_after_midnight(world):
    world.task("aftensmad", DAILY)
    world.house.prepare()
    h = world.at("2027-01-05 00:20")
    h.prepare()
    oid = world.occ("aftensmad")["id"]
    h.complete(world.a, oid)
    h.done_at(oid, True, "18:00")
    assert world.occ("aftensmad")["id"] != oid  # today still has its own
    h.done_at(oid, False, "00:10")
    assert world.occ("aftensmad") is None
    h.done_at(oid, True, "18:00")
    world.house.start(world.occ("aftensmad")["id"])
    h.done_at(oid, False, "00:10")
    assert world.occ("aftensmad")  # begun: it stays


def test_what_one_always_carries(world):
    world.task("t", WEEKLY, level=(2, 2))
    h = world.house
    h.save_always(world.a, {"label": "kor", "level": 2, "hours": 10, "shared": True})
    h.save_always(world.a, {"label": "hemmeligt", "level": 1, "hours": None})
    mine, seen = h.always(world.a)[world.a], h.always(world.b)[world.a]
    assert [x["points"] for x in mine] == [5, 7] == [x["points"] for x in seen]
    assert [x["label"] for x in mine] == ["kor", "hemmeligt"] and seen[1] == {"label": None, "points": 7}
    with pytest.raises(Invalid):
        h.save_always(world.b, {"label": "x", "level": 1, "hours": 1}, mine[0]["id"])  # not theirs
    h.remove_always(world.b, mine[0]["id"])
    h.save_always(world.a, {"label": "kor", "level": 3, "hours": 4, "shared": False}, mine[0]["id"])
    assert h.always(world.b)[world.a][0] == {"label": None, "points": 3}
    for wrong in ({"label": " "}, {"level": 4}, {"hours": 0}, {"hours": 101}, {"hours": "x"}, {"hours": float("nan")}):
        with pytest.raises(Invalid):
            h.save_always(world.a, {"label": "x", "level": 1, "hours": 1} | wrong)
    h.remove_always(world.a, mine[0]["id"])
    assert len(h.always(world.a)[world.a]) == 1


def test_the_time_of_the_morning_medicine_can_be_changed(world):
    h = world.at("2027-01-04 09:30")
    with pytest.raises(Invalid):
        h.medicine_time(world.a, "07:00")  # changing the time never marks it
    assert h.medicine_at(world.a) is None
    h.mark_medicine(world.a, True)
    h.mark_medicine(world.b, True)
    h.medicine_time(world.a, "07:10")
    assert (h.medicine_at(world.a), h.medicine_at(world.b)) == ("07.10", "09.30")
    for wrong in ("09:31", "x", None):
        with pytest.raises(Invalid):
            h.medicine_time(world.a, wrong)
    h.mark_medicine(world.a, True)
    assert h.medicine_at(world.a) == "07.10"
