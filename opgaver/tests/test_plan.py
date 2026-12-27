from datetime import date, time

import pytest

from opgaver import plan

MON = date(2027, 1, 4)  # week 1
DAILY = {"type": "weekdays", "days": [0, 1, 2, 3, 4, 5, 6], "weeks": "all"}


def d(day, month=1):
    return date(2027, month, day)


def test_even_and_odd_follow_the_calendar_week():
    assert plan.in_week("even", date(2026, 12, 21))      # week 52
    assert not plan.in_week("even", date(2026, 12, 28))  # week 53
    assert not plan.in_week("even", date(2027, 1, 4))    # week 1: two odd weeks in a row
    assert plan.in_week("even", date(2027, 1, 11))       # week 2


def test_weekday_tasks():
    tuesday_odd = {"type": "weekdays", "days": [1], "weeks": "odd"}
    due = lambda today, **k: plan.due_date(tuesday_odd, today, MON, k.get("last"), k.get("closed"))
    assert due(MON) is None
    assert due(d(5)) == d(5)
    assert due(d(7)) == d(5)            # the app was down on Tuesday
    assert due(d(7), last=d(5)) is None
    assert due(d(12), last=d(5)) is None  # week 2
    assert due(d(19), last=d(5)) == d(19)
    assert due(d(19), last=d(18), closed=d(18)) is None  # done the evening before


def test_a_missed_routine_does_not_come_back():
    assert plan.due_date(DAILY, d(6), MON, d(4), None) == d(6)
    five = {"type": "weekdays", "days": [0, 1, 2, 3, 4], "weeks": "all"}
    assert plan.due_date(five, d(9), MON, d(7), None) is None  # Saturday, Friday was missed


def test_interval_counts_from_when_it_was_last_done():
    every10 = {"type": "interval", "days": 10, "start": "2027-01-06"}
    assert plan.due_date(every10, d(5), MON, None, None) is None
    assert plan.due_date(every10, d(6), MON, None, None) == d(6)
    assert plan.due_date(every10, d(17), MON, d(6), d(8)) is None
    assert plan.due_date(every10, d(20), MON, d(6), d(8)) == d(20)


def test_once_and_need():
    once = {"type": "once", "date": "2027-01-10"}
    assert plan.due_date(once, d(9), MON, None, None) is None
    assert plan.due_date(once, d(11), MON, None, None) == d(10)
    assert plan.due_date(once, d(12), MON, d(10), d(11)) is None
    assert plan.due_date({"type": "need"}, d(9), MON, None, None) is None


@pytest.mark.parametrize("bad", [None, {}, {"type": "weekdays", "days": []}, {"type": "weekdays", "days": [7]},
                                 {"type": "interval", "days": 0}, {"type": "once", "date": "i morgen"}, {"type": "x"}])
def test_bad_rhythms_are_refused(bad):
    with pytest.raises(plan.Invalid):
        plan.check_rhythm(bad)


def c(name, level=1, deadline=False, routine=False, due=MON, minutes=10):
    return {"name": name, "level": level, "deadline": deadline, "routine": routine, "first_due": due, "minutes": minutes}


def names(chosen):
    return [x["name"] for x in chosen]


def test_choose_deadline_first_routines_last_one_hard():
    cands = [c("routine", routine=True), c("hard 1", 3), c("hard 2", 3), c("easy", 1, due=d(5)), c("deadline", 2, True, due=d(6))]
    assert names(plan.choose(cands)) == ["deadline", "hard 1", "easy"]
    assert names(plan.choose([c("hard 1", 3), c("hard 2", 3)])) == ["hard 1", "hard 2"]


def test_choose_on_a_low_day_takes_the_easiest():
    cands = [c("hard", 3), c("long", 1, minutes=60), c("short", 1, minutes=5), c("middle", 2)]
    assert names(plan.choose(cands, low=True)) == ["short", "long", "middle"]


def task(i, owner, levels, rhythm=DAILY):
    return {"id": i, "owner_id": owner, "rhythm": rhythm, "effort": {1: (levels[0], 10), 2: (levels[1], 20)}}


def test_load_uses_each_persons_own_points():
    tasks = [task(1, 1, (1, 3)), task(2, None, (2, 2)), task(3, 2, (1, 3), {"type": "after", "task": 1})]
    assert plan.load(tasks, [1, 2]) == {1: {"points": 14, "minutes": 105}, 2: {"points": 28, "minutes": 210}}


def test_suggest_never_makes_it_harder():
    weekly = {"type": "weekdays", "days": [5], "weeks": "all"}
    tasks = [task(1, 2, (1, 3)), task(2, 2, (3, 1)), task(3, 2, (2, 2), weekly)]
    found = plan.suggest(tasks, [1, 2])
    assert [s["task_id"] for s in found] == [1, 3]
    assert all(s["to"] == 1 for s in found)


def test_suggest_counts_what_one_always_carries():
    tasks = [task(1, 1, (2, 2))]
    assert plan.suggest([*tasks, task(2, 2, (2, 2))], [1, 2]) == []
    found = plan.suggest([*tasks, task(2, 2, (2, 2))], [1, 2], always={1: plan.always_points(2, 40)})
    assert [(s["task_id"], s["to"]) for s in found] == [(1, 2)]


def test_quiet_hours_cross_midnight():
    w = [{"days": [4], "from": "21:00", "to": "06:00"}]
    assert plan.is_quiet(w, 4, time(23)) and plan.is_quiet(w, 5, time(5, 59))
    assert not plan.is_quiet(w, 5, time(6)) and not plan.is_quiet(w, 4, time(5)) and not plan.is_quiet(w, 5, time(23))
