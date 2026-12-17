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
