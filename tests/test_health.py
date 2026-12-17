from datetime import UTC, datetime, timedelta

from dashboard.health import pipeline_health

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

from dashboard.health import stale_sources  # noqa: E402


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
