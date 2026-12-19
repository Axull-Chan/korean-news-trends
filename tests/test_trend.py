import pytest

from process.trend import rank_trends, trend_score, usual_level


def test_normal_level_scores_one():
    assert trend_score(10, [10, 10, 10], smoothing=1) == pytest.approx(1.0)


def test_spike_scores_above_one():
    # (20+1) / (5+1) = 3.5
    assert trend_score(20, [5, 5, 5], smoothing=1) == pytest.approx(3.5)


def test_drop_scores_below_one():
    assert trend_score(5, [20, 20], smoothing=1, min_count=1) < 1


def test_zero_history_gives_finite_score():
    # all previous windows had 0 mentions: (6+1) / (0+1) = 7, not infinity
    assert trend_score(6, [0, 0, 0, 0], smoothing=1) == pytest.approx(7.0)


def test_no_history_at_all_treated_as_zero_baseline():
    assert trend_score(6, [], smoothing=1) == pytest.approx(7.0)


def test_smoothing_dampens_small_counts():
    # 3 vs 1 is a 3x jump, but smoothing makes it count for less than 30 vs 10
    small = trend_score(3, [1], smoothing=1)
    large = trend_score(30, [10], smoothing=1)
    assert small < large


def test_below_min_count_returns_none():
    assert trend_score(2, [0, 0], min_count=3) is None
    assert trend_score(3, [0, 0], min_count=3) is not None


def test_zero_current_and_zero_history_with_min_count_zero():
    assert trend_score(0, [0, 0], smoothing=1, min_count=0) == pytest.approx(1.0)


@pytest.mark.parametrize("bad", [0, -1])
def test_smoothing_must_be_positive(bad):
    with pytest.raises(ValueError):
        trend_score(5, [0], smoothing=bad)


def test_negative_counts_rejected():
    with pytest.raises(ValueError):
        trend_score(5, [-1])


def test_rank_trends_fills_missing_windows_with_zero():
    # "탄핵" seen 9x now and 3x two windows ago; window 1 is missing -> counts as 0
    counts = {"탄핵": {0: 9, 2: 3}}
    [t] = rank_trends(counts, n_previous=2, smoothing=1)
    assert t.baseline == pytest.approx(1.5)
    assert t.score == pytest.approx(10 / 2.5)


def test_rank_trends_orders_by_score_and_drops_rare_words():
    counts = {
        "서울": {0: 30, 1: 30, 2: 30},  # always common -> score 1
        "탄핵": {0: 12, 1: 1, 2: 1},  # spiking
        "희귀": {0: 1},  # below min_count
        "과거": {1: 50},  # nothing in current window
    }
    ranked = rank_trends(counts, n_previous=2, smoothing=1, min_count=3)
    assert [t.keyword for t in ranked] == ["탄핵", "서울"]


def test_rank_trends_limit():
    counts = {f"k{i}": {0: 5 + i} for i in range(10)}
    assert len(rank_trends(counts, n_previous=3, limit=4)) == 4


def test_windows_not_collected_are_skipped():
    # window 2 was slept through: its 0 says nothing about the usual level
    assert usual_level({1: 10, 2: 0}, 2, [1.0, 1.0, 0.1]) == pytest.approx(10)
    assert usual_level({1: 10, 2: 0}, 2) == pytest.approx(5)


def test_usual_level_is_scaled_to_the_collected_time():
    # 6 articles in half a window = 12 per full one; half the current window -> expect 6
    assert usual_level({1: 6}, 1, [1.0, 0.5]) == pytest.approx(12)
    assert usual_level({1: 6}, 1, [0.5, 0.5]) == pytest.approx(6)


def test_without_a_well_collected_window_all_are_averaged():
    assert usual_level({1: 2, 2: 4}, 2, [1.0, 0.1, 0.0]) == pytest.approx(3)
    assert usual_level({0: 5}, 0, [1.0]) == 0
