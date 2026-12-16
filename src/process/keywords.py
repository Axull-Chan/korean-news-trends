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


def extract_keywords(text: str) -> list[str]:
    """Return unique keywords in order of first appearance."""
    if not text:
        return []
    stop = stopwords()
    found: dict[str, None] = {}
    for tok in _kiwi().tokenize(text):
        if tok.tag in NOUN_TAGS and len(tok.form) >= MIN_KO_LEN:
            word = tok.form
        elif tok.tag == FOREIGN_TAG and len(tok.form) >= MIN_FOREIGN_LEN:
            word = tok.form.upper()
        else:
            continue
        if word not in stop and word.lower() not in stop:
            found.setdefault(word, None)
    return list(found)
