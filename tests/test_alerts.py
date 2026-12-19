"""Alert rules: when a notification is sent, and when it is not."""

from datetime import UTC, datetime, timedelta

import pytest

from alerts import check
from alerts.check import decide_health, decide_stories, fresh_state

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
MIN = timedelta(minutes=1)


def run(state, levels, start=NOW):
    """Feed one level per minute; return the titles of all notifications."""
    out = []
    for i, level in enumerate(levels):
        out += [n.title for n in decide_health(state, level, f"msg {i}", start + i * MIN)]
    return out


def test_healthy_start_is_silent():
    assert run(fresh_state(), ["ok"] * 5) == []


def test_problem_is_announced_once_after_two_checks_then_recovery():
    titles = run(fresh_state(), ["ok", "ok", "warning", "warning", "warning", "ok", "ok"])
    assert titles == [check.TITLES["warning"], check.TITLES["ok"]]


def test_a_one_check_blip_is_ignored():
    # e.g. the consumer briefly behind while a 10-minute batch arrives
    assert run(fresh_state(), ["ok", "ok", "warning", "ok", "ok"]) == []


def test_worsening_is_announced():
    titles = run(fresh_state(), ["ok", "ok", "warning", "warning", "error", "error"])
    assert titles == [check.TITLES["warning"], check.TITLES["error"]]


def test_problem_at_first_check_is_announced():
    assert run(fresh_state(), ["error", "error"]) == [check.TITLES["error"]]


def test_reminder_while_problem_lasts():
    state = fresh_state()
    run(state, ["error", "error"])
    later = NOW + check.REMIND_EVERY + MIN
    assert run(state, ["error"], start=later - 2 * MIN) == []  # not yet 6 h
    (reminder,) = decide_health(state, "error", "still down", later)
    assert reminder.message.startswith("Still, after 6 h")


def story(first_ago, outlets, ids, title="헌재 첫 평의"):
    return {
        "title": title,
        "first": (NOW - first_ago).isoformat(),
        "article_count": len(ids),
        "sources": [{"source": f"s{i}"} for i in range(outlets)],
        "articles": [{"id": i} for i in ids],
    }


def test_stories_first_run_only_remembers():
    state = fresh_state()
    assert decide_stories(state, [story(timedelta(hours=1), 7, [1, 2, 3])], NOW) == []
    assert state["stories"] == [[1, 2, 3]]


@pytest.mark.parametrize(
    "candidate, announced",
    [
        (story(timedelta(minutes=40), 7, [10, 11]), True),  # big and fresh
        (story(timedelta(minutes=40), 6, [10, 11]), False),  # too few outlets
        (story(timedelta(hours=7), 8, [10, 11]), False),  # old news by now
        (story(timedelta(minutes=40), 9, [3, 12]), False),  # the story already announced, grown
    ],
)
def test_big_story_rules(candidate, announced):
    state = fresh_state()
    decide_stories(state, [story(timedelta(hours=1), 7, [1, 2, 3])], NOW)  # seed
    notices = decide_stories(state, [candidate], NOW)
    assert bool(notices) == announced
    if announced:
        assert notices[0].title == "📰 Big story: 7 outlets"
        assert notices[0].message == "헌재 첫 평의 (2 articles in 40 min)"
        assert decide_stories(state, [candidate], NOW + MIN) == []  # only once


def test_check_survives_an_unreachable_api(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(check, "API", "http://127.0.0.1:9")  # nothing listens there
    sent = []
    monkeypatch.setattr(check, "notify", sent.append)
    assert check.check(NOW) == []  # first failed check: could be a blip
    (notice,) = check.check(NOW + MIN)
    assert notice.title == check.TITLES["error"]
    assert "Is Docker running?" in notice.message
    assert sent == [notice]


def test_notification_text_is_passed_as_arguments(monkeypatch):
    calls = []
    monkeypatch.setattr(check.subprocess, "run", lambda args, **kw: calls.append(args))
    check.notify(check.Notice('a" & do shell script "x', "b"))
    (args,) = calls
    assert args[-2:] == ['a" & do shell script "x', "b"]  # never pasted into the script
    assert "do shell script" not in args[2]


def test_waking_up_is_silent_and_starts_confirmation_again(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(check, "notify", lambda n: None)
    health = {"level": "ok", "message": "fine"}
    monkeypatch.setattr(check, "fetch", lambda p: health if "health" in p else {"stories": []})
    for i in range(2):
        check.check(NOW + i * MIN)
    health |= {"level": "error", "message": "silent"}
    assert check.check(NOW + 2 * MIN) == []  # one bad check, then the computer sleeps
    woke = NOW + timedelta(hours=2)
    assert check.check(woke) == []  # not counted as the second bad check in a row
    health |= {"level": "ok", "catching_up": True}
    assert check.check(woke + MIN) == []
    health |= {"level": "error", "catching_up": False}
    assert len(check.check(woke + 2 * MIN)) == 1  # still down after waking up: a real problem
