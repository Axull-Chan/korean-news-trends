"""Korean noun extraction with kiwipiepy (pure Python wheel, no Java)."""

from dataclasses import dataclass
from functools import cache
from pathlib import Path

from kiwipiepy import Kiwi

# NNG = common noun, NNP = proper noun, SL = foreign letters (e.g. "AI", "SK")
NOUN_TAGS = {"NNG", "NNP"}
FOREIGN_TAG = "SL"
MIN_KO_LEN = 2  # single-syllable nouns (것, 수, 등) are almost always noise
MIN_FOREIGN_LEN = 2

# Endings that make a new noun are kept: 영유권, 대학생, 지지율, 허가제 (not 영유, 대학,
# 지지, 허가). Others are dropped: plural 들 (학생들 -> 학생), 적/별/상/용 (정치적, 단계별),
# 님, 씩, 째 ... kiwipiepy tags all of them XSN.
SUFFIX_TAG = "XSN"
JOINED_SUFFIXES = frozenset("권제율률계생층력론류치화성자산설기가")  # one syllable each

# Names the model does not know and cuts up (마러라고 -> 마러 + "이라고")
EXTRA_NAMES = ("마러라고",)

# Two names for one thing, counted as one so a topic is not listed twice: {other: shown}.
# Only whole keywords: compounds such as 인공지능기본법 stay as they are.
ALIASES = {
    "토허구역": "토지거래허가구역",
    "토허제": "토지거래허가제",
    "인공지능": "AI",
}

STOPWORDS_FILE = Path(__file__).with_name("stopwords.txt")


@cache
def _kiwi() -> Kiwi:
    kiwi = Kiwi()  # loading the model takes ~1s, so do it once
    for name in EXTRA_NAMES:
        kiwi.add_user_word(name, "NNP")
    return kiwi


@cache
def stopwords() -> frozenset[str]:
    lines = STOPWORDS_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(w.strip() for w in lines if w.strip() and not w.startswith("#"))


def canonical(keyword: str) -> str:
    """The form a keyword is stored under: the shown name if it has several."""
    return ALIASES.get(keyword, keyword)


def full_terms(typed: str) -> list[str]:
    """Stored names for other names containing what was typed: 토허 -> 토지거래허가구역, ..."""
    return [shown for other, shown in ALIASES.items() if typed in other]


@dataclass
class Word:
    """A noun or foreign word, with any JOINED_SUFFIXES already attached."""

    form: str
    tag: str
    start: int
    end: int
    name: str | None = None  # the proper noun inside it: 한국 in 한국산


# Nouns written together without a space form one compound: 탄핵+소추 -> 탄핵소추,
# 개인+정보 -> 개인정보, 정상+회담 -> 정상회담. Longer runs than this are more likely
# missing spaces than a real compound, so they are kept as separate words.
MAX_COMPOUND_PARTS = 4


def _noun_runs(tokens, stop: frozenset[str]) -> list[list[Word]]:
    """Group noun/foreign words that touch each other in the text (no space between)."""
    runs: list[list[Word]] = []
    for tok in tokens:
        prev = runs[-1][-1] if runs and runs[-1] else None
        touches = prev is not None and tok.start == prev.end
        ending = tok.tag == SUFFIX_TAG and tok.form in JOINED_SUFFIXES
        if ending and touches and prev.form not in stop:  # 개인 is filler: so is 개인화
            prev.form += tok.form
            prev.end += tok.len
            continue
        if tok.tag not in NOUN_TAGS and tok.tag != FOREIGN_TAG:
            runs.append([])  # anything else (particle, verb, number, symbol) breaks a run
            continue
        if tok.tag in ("NNP", FOREIGN_TAG) and _form(tok) in stop:
            # Photo credits like "/AFP연합뉴스" are glued to the next sentence in many
            # summaries: a stopword NAME is never part of a real compound, so cut there.
            runs.append([])
            continue
        name = tok.form if tok.tag == "NNP" else None
        word = Word(_form(tok), tok.tag, tok.start, tok.start + tok.len, name)
        if touches:
            runs[-1].append(word)
        else:
            runs.append([word])
    return [r for r in runs if r]


def _form(tok) -> str:
    return tok.form.upper() if tok.tag == FOREIGN_TAG else tok.form


def _single(word: Word) -> str | None:
    """A standalone word, or None if it is too short."""
    shortest = MIN_FOREIGN_LEN if word.tag == FOREIGN_TAG else MIN_KO_LEN
    return word.form if len(word.form) >= shortest else None


def _name(word: Word) -> str | None:
    return word.name if word.name and len(word.name) >= MIN_KO_LEN else None


def extract_keywords(text: str) -> list[str]:
    """Return unique keywords in order of first appearance.

    Compounds replace their parts (개인정보, not 개인 + 정보), except that proper nouns
    inside a compound are also kept, so names stay searchable (트럼프 in 트럼프정부).
    """
    if not text:
        return []
    stop = stopwords()
    found: dict[str, None] = {}

    def add(word: str | None) -> None:
        if word and word not in stop and word.lower() not in stop:
            found.setdefault(canonical(word), None)

    for run in _noun_runs(_kiwi().tokenize(text), stop):
        if len(run) == 1 or len(run) > MAX_COMPOUND_PARTS:
            for word in run:
                add(_single(word))
                add(_name(word))
            continue
        if all(w.form in stop or len(w.form) < MIN_KO_LEN for w in run):
            continue  # made only of filler words, e.g. 현지+시간 ("local time")
        add("".join(w.form for w in run))
        for word in run:
            add(_name(word))
    return list(found)
