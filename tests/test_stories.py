from process.stories import group_stories


def corpus(stories: dict[str, list[set[str]]], filler: int = 200):
    """Headline keywords per article id, plus unrelated filler headlines (a real day)."""
    headlines, sources, i = {}, {}, 0
    for _, items in stories.items():
        for n, kws in enumerate(items):
            headlines[i], sources[i] = kws, f"src{n % 3}"
            i += 1
    for n in range(filler):
        headlines[i], sources[i] = {f"filler{n}", f"other{n}"}, f"src{n % 5}"
        i += 1
    return headlines, sources


PYEONGTAEK = [{"평택", "창고", "붕괴"}, {"평택", "창고", "고립"}, {"평택", "창고", "붕괴", "구조"}]
TRUCE = [{"무역휴전", "연장", "미중"}, {"무역휴전", "연장"}, {"무역휴전", "연장", "회담"}]


def test_two_events_become_two_stories():
    stories = group_stories(*corpus({"a": PYEONGTAEK, "b": TRUCE}))
    assert len(stories) == 2
    assert {frozenset(s.keywords[:2]) for s in stories} == {
        frozenset({"평택", "창고"}),
        frozenset({"무역휴전", "연장"}),
    }
    assert all(len(s.article_ids) == 3 for s in stories)


def test_one_shared_common_word_does_not_merge_events():
    film = [{"어벤져스", "개봉", "돌파"}, {"어벤져스", "개봉", "돌파"}, {"어벤져스", "개봉"}]
    leave = [{"육아휴직", "아빠", "돌파"}, {"육아휴직", "아빠", "돌파"}, {"육아휴직", "아빠"}]
    stories = group_stories(*corpus({"film": film, "leave": leave}))
    assert len(stories) == 2
    for s in stories:
        assert not ({"어벤져스", "육아휴직"} <= set(s.keywords))


def test_single_source_series_is_not_a_story():
    headlines, sources = corpus({"a": PYEONGTAEK})
    for a in range(3):
        sources[a] = "same-outlet"
    assert group_stories(headlines, sources) == []


def test_most_typical_article_first_then_newest():
    items = [{"평택", "창고", "붕괴"}, {"평택", "창고"}, {"평택", "창고"}, {"평택", "창고", "붕괴"}]
    (story,) = group_stories(*corpus({"a": items}))
    assert story.keywords[:3] == ["창고", "평택", "붕괴"]
    # ids 0 and 3 have all three story keywords; the newer one (3) comes first
    assert story.article_ids[:2] == [3, 0]
    assert story.sources == 3


def test_quiet_window_with_one_event_still_shows_it():
    # Louvain on a tiny graph would split even a perfect match into single articles
    # (a quiet hour has ~100 headlines; this one has 43)
    assert len(group_stories(*corpus({"a": [{"평택", "창고"}] * 3}, filler=40))) == 1


def test_big_linked_group_is_split_into_events():
    # two events chained by one article that mentions both: still two stories
    a = [{"평택", "창고", "붕괴"}] * 4
    b = [{"무역휴전", "연장", "회담"}] * 4
    both = [{"평택", "창고", "무역휴전", "연장"}]
    stories = group_stories(*corpus({"a": a, "b": b, "both": both}))
    assert len(stories) == 2


def test_empty_and_tiny_inputs():
    assert group_stories({}, {}) == []
    assert group_stories({1: {"평택", "창고"}}, {1: "x"}) == []


def test_loose_chain_is_split_again(monkeypatch):
    # Louvain returns one big group holding three events in a row; only the links tell
    import networkx as nx

    from process import stories

    g = nx.Graph()
    for start in (0, 10, 20, 30, 40, 50, 60, 70):  # eight tight events...
        g.add_edges_from((a, b, {"weight": 5}) for a in range(start, start + 5)
                         for b in range(a + 1, start + 5))  # fmt: skip
        if start:
            g.add_edge(start - 10, start, weight=5)  # ...chained by single links
    real, calls = stories._louvain, []

    def first_call_fails_to_split(graph):
        calls.append(len(graph))
        return [set(graph)] if len(calls) == 1 else real(graph)

    monkeypatch.setattr(stories, "_louvain", first_call_fails_to_split)
    parts = stories._communities(g)
    assert len(parts) > 1 and calls == [40, 40]
