from datetime import UTC, datetime, timedelta

from web.health import pipeline_health

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)


def status(**kw):
    base = {"updated_at": NOW - timedelta(seconds=10), "lag": 0, "dlq_total": 0}
    return base | kw


def test_never_reported():
    assert pipeline_health(None, NOW)[0] == "warning"


def test_healthy():
    assert pipeline_health(status(), NOW) == ("ok", "Pipeline healthy.")


def test_silent_consumer_is_an_error_even_if_last_lag_was_zero():
    level, msg = pipeline_health(status(updated_at=NOW - timedelta(minutes=5)), NOW)
    assert level == "error" and "5 min" in msg


def test_behind_and_dlq_are_warnings():
    assert pipeline_health(status(lag=5000), NOW)[0] == "warning"
    assert "DLQ" in pipeline_health(status(dlq_total=2), NOW)[1]


def test_unknown_lag_is_not_an_alarm():
    assert pipeline_health(status(lag=None), NOW)[0] == "ok"


# ---------- stale sources ----------

from web.health import stale_sources  # noqa: E402


def src(name, silent_h, per_hour, history_h=24):
    return {
        "source": name,
        "last_new": NOW - timedelta(hours=silent_h),
        "since": NOW - timedelta(hours=history_h),
        "published": round(per_hour * history_h),
    }


def test_fast_source_silent_for_an_hour_is_stale():
    [s] = stale_sources([src("yonhap", 1, 17)], NOW)
    assert s.source == "yonhap" and round(s.usual_per_hour) == 17


def test_slow_source_gets_more_time():
    # ~1.3/h (like sbs): 1 h of silence is normal, 5 h is not
    assert stale_sources([src("sbs", 1, 1.3)], NOW) == []
    assert [s.source for s in stale_sources([src("sbs", 5, 1.3)], NOW)] == ["sbs"]


def test_never_after_one_empty_run_or_without_history():
    assert stale_sources([src("yonhap", 0.2, 100)], NOW) == []  # under 30 min
    assert stale_sources([src("new", 3, 10, history_h=2)], NOW) == []  # under 6 h of data


def test_stale_shows_as_warning_after_consumer_checks():
    stale = stale_sources([src("hankyung", 3, 4)], NOW)
    level, msg = pipeline_health(status(), NOW, stale)
    assert level == "warning" and "hankyung for 3.0 h" in msg
    # a dead consumer is still the more important message
    dead = status(updated_at=NOW - timedelta(minutes=10))
    assert pipeline_health(dead, NOW, stale)[0] == "error"


# ---------- backups ----------

import os  # noqa: E402

from web.health import newest_backup  # noqa: E402


def test_newest_backup_ignores_half_written_and_other_files(tmp_path):
    assert newest_backup(tmp_path, "news") is None
    old, new = tmp_path / "news_20261215T180000Z.dump", tmp_path / "news_20261216T180000Z.dump"
    for f, t in [(old, 1_000), (new, 2_000)]:
        f.write_bytes(b"x")
        os.utime(f, (t, t))
    (tmp_path / ".news_20261217T180000Z.dump.partial").write_bytes(b"x")
    (tmp_path / "airflow_20261217T180000Z.dump").write_bytes(b"x")
    assert newest_backup(tmp_path, "news") == datetime.fromtimestamp(2_000, tz=UTC)


def test_old_backup_warns_but_no_backup_yet_does_not():
    assert pipeline_health(status(), NOW, last_backup=None)[0] == "ok"
    assert pipeline_health(status(), NOW, last_backup=NOW - timedelta(hours=20))[0] == "ok"
    level, msg = pipeline_health(status(), NOW, last_backup=NOW - timedelta(hours=50))
    assert level == "warning" and "50 h old" in msg


# ---------- sleep ----------

from process.coverage import collected_spans  # noqa: E402
from web.awake import AwakeClock  # noqa: E402
from web.health import CATCHING_UP  # noqa: E402


def test_silence_during_sleep_is_not_a_crash_but_silence_after_it_is():
    slept = status(updated_at=NOW - timedelta(hours=2))
    just_woke = pipeline_health(slept, NOW, awake_since=NOW - timedelta(seconds=30))
    assert just_woke == ("ok", CATCHING_UP)
    later = pipeline_health(slept, NOW, awake_since=NOW - timedelta(minutes=5))
    assert later[0] == "error" and "Consumer silent" in later[1]


def test_no_fetches_while_awake_is_an_error():
    s = status(last_message_at=NOW - timedelta(minutes=40))
    level, msg = pipeline_health(s, NOW, awake_since=NOW - timedelta(hours=3))
    assert level == "error" and "Airflow" in msg
    woke = pipeline_health(s, NOW, awake_since=NOW - timedelta(minutes=5))
    assert woke == ("ok", CATCHING_UP)


def test_sources_are_not_blamed_for_hours_without_fetching():
    rows = [src("yonhap", 10, 11)]
    assert stale_sources(rows, NOW)  # what used to raise the false alarm
    asleep = collected_spans([NOW - timedelta(hours=10), NOW - timedelta(minutes=5)])
    # 85 min noticed x 11/h would be plenty, so use a slower source for "not enough yet"
    assert stale_sources([src("khan", 10, 3.8)], NOW, asleep) == []
    awake = collected_spans([NOW - timedelta(minutes=10 * i) for i in range(144)])
    assert [s.source for s in stale_sources(rows, NOW, awake)] == ["yonhap"]


def test_awake_clock_notices_a_jump():
    clock = AwakeClock(NOW)
    assert clock.tick(NOW + timedelta(seconds=10)) == NOW
    woke = NOW + timedelta(hours=1)
    assert clock.tick(woke) == woke
    assert clock.tick(woke + timedelta(seconds=10)) == woke
