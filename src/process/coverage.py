"""Which stretches of time were actually collected?

Nothing is fetched while the computer sleeps. Feeds also list recent items, so the first
fetch afterwards recovers the last stretch before it, but not more: after an 11-hour gap
on 2026-12-18, the ~90 minutes before the next fetch were nearly complete and the hours
before that had 10-20 articles instead of hundreds. So a moment counts as collected when
a fetch followed within RECOVERY; hourly wake-ups lose nothing, long sleeps do.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta

RECOVERY = timedelta(minutes=90)

Spans = list[tuple[datetime, datetime]]


def collected_spans(fetches: Iterable[datetime]) -> Spans:
    """Merged (start, end) stretches covered by the fetches, oldest first."""
    spans: Spans = []
    for t in sorted(fetches):
        start = t - RECOVERY
        if spans and start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], t)
        else:
            spans.append((start, t))
    return spans


def collected_time(spans: Spans, start: datetime, end: datetime) -> timedelta:
    """How much of start..end was collected."""
    total = timedelta()
    for a, b in spans:
        total += max(timedelta(), min(b, end) - max(a, start))
    return total


def window_coverage(spans: Spans, now: datetime, length: timedelta, n_previous: int) -> list[float]:
    """Collected share (0..1) of the current window (index 0) and the ones before it."""
    return [
        collected_time(spans, now - (i + 1) * length, now - i * length) / length
        for i in range(n_previous + 1)
    ]
