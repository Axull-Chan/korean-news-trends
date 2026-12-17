"""Korean noun extraction with kiwipiepy (pure Python wheel, no Java)."""

from functools import cache
from pathlib import Path

from kiwipiepy import Kiwi

# NNG = common noun, NNP = proper noun, SL = foreign letters (e.g. "AI", "SK")
NOUN_TAGS = {"NNG", "NNP"}
FOREIGN_TAG = "SL"
MIN_KO_LEN = 2  # single-syllable nouns (것, 수, 등) are almost always noise
MIN_FOREIGN_LEN = 2

STOPWORDS_FILE = Path(__file__).with_name("stopwords.txt")


@cache
def _kiwi() -> Kiwi:
    return Kiwi()  # loading the model takes ~1s, so do it once


@cache
def stopwords() -> frozenset[str]:
    lines = STOPWORDS_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(w.strip() for w in lines if w.strip() and not w.startswith("#"))


# Nouns written together without a space form one compound: 인공+지능 -> 인공지능,
# 개인+정보 -> 개인정보, 정상+회담 -> 정상회담. Longer runs than this are more likely
# missing spaces than a real compound, so they are kept as separate words.
MAX_COMPOUND_PARTS = 4


def _noun_runs(tokens, stop: frozenset[str]) -> list[list]:
    """Group noun/foreign tokens that touch each other in the text (no space between)."""
    runs: list[list] = []
    for tok in tokens:
        if tok.tag not in NOUN_TAGS and tok.tag != FOREIGN_TAG:
            runs.append([])  # anything else (particle, verb, number, symbol) breaks a run
            continue
        if tok.tag in ("NNP", FOREIGN_TAG) and _form(tok) in stop:
            # Photo credits like "/AFP연합뉴스" are glued to the next sentence in many
            # summaries: a stopword NAME is never part of a real compound, so cut there.
            runs.append([])
            continue
        prev = runs[-1][-1] if runs and runs[-1] else None
        if prev is not None and tok.start == prev.start + prev.len:
            runs[-1].append(tok)
        else:
            runs.append([tok])
    return [r for r in runs if r]


def _form(tok) -> str:
    return tok.form.upper() if tok.tag == FOREIGN_TAG else tok.form


def _single(tok) -> str | None:
    """Rules for a standalone word (unchanged from before compounds)."""
    if tok.tag in NOUN_TAGS and len(tok.form) >= MIN_KO_LEN:
        return tok.form
    if tok.tag == FOREIGN_TAG and len(tok.form) >= MIN_FOREIGN_LEN:
        return tok.form.upper()
    return None


def extract_keywords(text: str) -> list[str]:
    """Return unique keywords in order of first appearance.

    Compounds replace their parts (인공지능, not 인공 + 지능), except that proper nouns
    inside a compound are also kept, so names stay searchable (트럼프 in 트럼프정부).
    """
    if not text:
        return []
    stop = stopwords()
    found: dict[str, None] = {}

    def add(word: str | None) -> None:
        if word and word not in stop and word.lower() not in stop:
            found.setdefault(word, None)

    for run in _noun_runs(_kiwi().tokenize(text), stop):
        if len(run) == 1 or len(run) > MAX_COMPOUND_PARTS:
            for tok in run:
                add(_single(tok))
            continue
        if all(_form(t) in stop or len(t.form) < MIN_KO_LEN for t in run):
            continue  # made only of filler words, e.g. 현지+시간 ("local time")
        add("".join(_form(t) for t in run))
        for tok in run:
            if tok.tag == "NNP":
                add(_single(tok))
    return list(found)
