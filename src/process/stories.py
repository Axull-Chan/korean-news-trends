"""Group articles into stories: one news event, reported by several outlets.

Two articles are about the same event when their HEADLINES share at least two keywords
that are rare in the window (평택 + 창고, 무역휴전 + 연장). Sharing one word is not enough:
여성 or 돌파 alone would join a stabbing with a war-heroine's flag, or a film with
parental-leave statistics. Linked articles are split into communities (Louvain), so one
article that mentions two events does not merge them.

Why headlines and not summaries: headlines name the event. Summaries add filler words
(강화, 역량, 다양) shared by unrelated press releases, and daily roundups
("[이시각헤드라인]") mention every topic in one summary.

Parameters were picked by reading the stories they produce on real data (2026-12-17):
see README "Stories".
"""

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations

import networkx as nx

MIN_LINK_RARITY = 1.4  # shared words' rarity must add up to 1.4 x ln(number of headlines)
MAX_KEYWORD_SHARE = 0.06  # a word in more than 6% of headlines is too broad to link two
MIN_KEYWORD_LIMIT = 20  # ...but always allow words in up to 20 headlines (small windows)
SPLIT_ABOVE = 6  # a linked group of more articles may hold several events: split it
RESOLUTION = 1.0  # Louvain, per linked group: higher = smaller, more specific stories
# Share of article pairs linked directly. Below this a "story" is a chain of different
# events (local news - weather - ...), so it is split once more. Real ones are at 0.2-1.0.
MIN_DENSITY = 0.15
MIN_STORY_ARTICLES = 3
MIN_STORY_SOURCES = 2  # one outlet's series is not a story
KEYWORD_SHARE_IN_STORY = 0.3  # story keywords: in at least 30% of its headlines
SEED = 42  # Louvain is randomised; fixed so stories do not reshuffle on every refresh


@dataclass
class Story:
    keywords: list[str]  # most common in the story first
    article_ids: list[int] = field(default_factory=list)  # most typical first
    sources: int = 0


def _links(headlines: dict[int, set[str]]) -> nx.Graph:
    n = len(headlines)
    df = Counter(k for kws in headlines.values() for k in kws)
    max_df = max(MIN_KEYWORD_LIMIT, MAX_KEYWORD_SHARE * n)
    by_word: dict[str, list[int]] = defaultdict(list)
    for a, kws in headlines.items():
        for k in kws:
            if 2 <= df[k] <= max_df:
                by_word[k].append(a)
    shared: dict[tuple[int, int], list[str]] = defaultdict(list)
    for k, ids in by_word.items():
        for pair in combinations(sorted(ids), 2):
            shared[pair].append(k)
    min_weight = MIN_LINK_RARITY * math.log(n)
    g = nx.Graph()
    for (a, b), words in shared.items():
        weight = sum(math.log(n / df[k]) for k in words)  # rarer shared words count more
        if len(words) >= 2 and weight >= min_weight:
            g.add_edge(a, b, weight=weight)
    return g


def _louvain(g: nx.Graph) -> list[set[int]]:
    return nx.community.louvain_communities(g, weight="weight", resolution=RESOLUTION, seed=SEED)


def _communities(g: nx.Graph) -> list[set[int]]:
    """Split each linked group into events. Louvain judges a split against the graph it is
    given, so it runs on one group at a time: on the whole graph a small group (a quiet
    hour with one event) would be broken into single articles."""
    out = []
    for group in nx.connected_components(g):
        if len(group) <= SPLIT_ABOVE:
            out.append(group)
        else:
            for part in _louvain(g.subgraph(group)):
                sub = g.subgraph(part)
                chain = len(part) > SPLIT_ABOVE and nx.density(sub) < MIN_DENSITY
                out.extend(_louvain(sub) if chain else [part])
    return out


def group_stories(
    headlines: dict[int, set[str]], sources: dict[int, str], limit: int = 20
) -> list[Story]:
    """Stories among articles (id -> keywords of its headline), most articles first."""
    if len(headlines) < MIN_STORY_ARTICLES:
        return []
    g = _links(headlines)
    if g.number_of_edges() == 0:
        return []
    stories = []
    for ids in _communities(g):
        n_sources = len({sources[a] for a in ids})
        if len(ids) < MIN_STORY_ARTICLES or n_sources < MIN_STORY_SOURCES:
            continue
        counts = Counter(k for a in ids for k in headlines[a])
        need = max(2, KEYWORD_SHARE_IN_STORY * len(ids))
        keywords = [
            k for k, c in sorted(counts.items(), key=lambda kc: (-kc[1], kc[0])) if c >= need
        ]
        top = set(keywords)
        # most typical article first: most story keywords in its headline, then newest
        ordered = sorted(ids, key=lambda a: (len(headlines[a] & top), a), reverse=True)
        stories.append(Story(keywords, ordered, n_sources))
    stories.sort(key=lambda s: (-len(s.article_ids), -s.sources, s.article_ids[0]))
    return stories[:limit]
