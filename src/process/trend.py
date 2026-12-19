"""Trend score: is a keyword mentioned more now than it usually is?

    score = (current + smoothing) / (baseline + smoothing)

- current   = articles mentioning the keyword in the latest window (e.g. last 1h)
- baseline  = average over the previous N windows of the same length
              (windows with no mentions count as 0, they are not skipped; windows that
              were mostly not collected, e.g. the computer slept, ARE skipped, and the
              rest is scaled to the collected time: see process/coverage.py)
- smoothing = a small constant added to both sides (additive / Laplace smoothing).
              Without it, a word seen 1x after 0x would have an infinite score, and
              1 -> 2 mentions would look as big as 100 -> 200.
- min_count = ignore keywords with fewer mentions than this right now: tiny counts
              are noise, not trends.

Reading it: 1.0 = normal level, 3.0 = three times its usual level.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

DEFAULT_SMOOTHING = 1.0
DEFAULT_MIN_COUNT = 3
# Skip earlier windows of which less than this share was collected. A quarter of a day,
# scaled up, is a rough guide; much less would blow up a handful of articles.
MIN_COVERAGE = 0.25


@dataclass(frozen=True)
class Trend:
    keyword: str
    current: int
    baseline: float
    score: float


def trend_score(
    current: int,
    history: Sequence[int],
    smoothing: float = DEFAULT_SMOOTHING,
    min_count: int = DEFAULT_MIN_COUNT,
) -> float | None:
    """Return the score, or None when `current` is below `min_count`.

    Empty history (no previous windows at all) is treated as a baseline of 0.
    """
    if smoothing <= 0:
        raise ValueError("smoothing must be > 0, otherwise zero history divides by zero")
    if current < 0 or any(h < 0 for h in history):
        raise ValueError("counts cannot be negative")
    if current < min_count:
        return None
    baseline = sum(history) / len(history) if history else 0.0
    return (current + smoothing) / (baseline + smoothing)


def usable_windows(n_previous: int, coverage: Sequence[float] | None = None) -> list[int]:
    """The earlier windows (1 = the one before now) collected well enough to compare with."""
    return [i for i in range(1, n_previous + 1) if coverage is None or coverage[i] >= MIN_COVERAGE]


def usual_level(
    buckets: Mapping[int, int], n_previous: int, coverage: Sequence[float] | None = None
) -> float:
    """Articles to expect in the current window, judging by the earlier ones.

    `coverage[i]` = collected share of window i (0 = current); None = all fully collected.
    Scaled to the collected time on both sides: if half of the current window was slept
    through, only half the usual number is expected in it. If no window was collected well
    enough, all are averaged as they are: poor, but better than ranking by raw counts.
    """
    usable = usable_windows(n_previous, coverage)
    if not usable:
        return sum(buckets.get(i, 0) for i in range(1, n_previous + 1)) / max(n_previous, 1)
    total = sum(buckets.get(i, 0) for i in usable)
    if coverage is None:
        return total / len(usable)
    return total / sum(coverage[i] for i in usable) * coverage[0]


def rank_trends(
    counts: Mapping[str, Mapping[int, int]],
    n_previous: int,
    smoothing: float = DEFAULT_SMOOTHING,
    min_count: int = DEFAULT_MIN_COUNT,
    limit: int | None = None,
    coverage: Sequence[float] | None = None,
) -> list[Trend]:
    """Score every keyword and sort by score (then current count).

    `counts[keyword][bucket]` = articles in that window. Bucket 0 is the current
    window, 1 the one before, ... up to `n_previous`. Missing buckets mean 0.
    `coverage` is described in usual_level().
    """
    trends = []
    for keyword, buckets in counts.items():
        current = buckets.get(0, 0)
        baseline = usual_level(buckets, n_previous, coverage)
        score = trend_score(current, [baseline], smoothing, min_count)
        if score is None:
            continue
        trends.append(Trend(keyword, current, baseline, score))
    trends.sort(key=lambda t: (-t.score, -t.current, t.keyword))
    return trends[:limit] if limit else trends
