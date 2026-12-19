"""Which time was collected, judged by the fetches."""

from datetime import UTC, datetime, timedelta

import pytest

from process.coverage import RECOVERY, collected_spans, collected_time, window_coverage

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
H = timedelta(hours=1)


def test_hourly_wakeups_leave_no_gap():
    spans = collected_spans([NOW - i * H for i in range(5)])
    assert spans == [(NOW - 4 * H - RECOVERY, NOW)]


def test_long_sleep_is_a_gap_up_to_what_the_next_fetch_recovers():
    spans = collected_spans([NOW, NOW - 11 * H])
    assert len(spans) == 2
    assert collected_time(spans, NOW - 11 * H, NOW) == RECOVERY


def test_window_coverage_newest_first():
    spans = collected_spans([NOW - timedelta(minutes=10 * i) for i in range(7)])  # last hour
    assert window_coverage(spans, NOW, H, 3) == pytest.approx([1.0, 1.0, 0.5, 0.0])


def test_no_fetches_at_all():
    assert window_coverage([], NOW, H, 1) == [0, 0]
