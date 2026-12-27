"""Turn Thai words that someone typed by ear in English letters into Thai script."""

import re
from difflib import SequenceMatcher
from functools import cache

from pythainlp.corpus import ttc
from pythainlp.transliterate import romanize

COMMON_WORDS = 6000
MIN_SIMILARITY = 0.8

# People spell the same Thai sound in several ways. Each pair maps one of them to a shared form.
SPELLINGS = [
    ("uwa", "ua"),
    ("th", "t"),
    ("ph", "p"),
    ("kh", "k"),
    ("j", "ch"),
    ("g", "k"),
    ("ee", "i"),
    ("oo", "u"),
    ("aew", "aeo"),
    ("ay", "ai"),
    ("er", "oe"),
    ("or", "o"),
]

# The word counts come from textbooks. In songs these words win over others that sound the same.
# The first one is also misread by the romanizer.
LYRIC_WORDS = {"khrai": "ใคร", "chai": "ใจ", "yang": "ยัง", "ko": "ก็"}


def to_thai(words: str) -> str:
    """Return the closest common Thai word for each word, leaving out those with none.

    A left-out word costs a search less than a wrong one does.
    """
    matches = (_closest(_sound(word)) for word in re.findall(r"[a-z]+", words.lower()))
    return " ".join(match for match in matches if match)


def _closest(sound: str) -> str | None:
    best, best_similarity = None, MIN_SIMILARITY
    matcher = SequenceMatcher(b=sound, autojunk=False)
    for candidate, word in _words_by_sound().items():
        matcher.set_seq1(candidate)
        if matcher.quick_ratio() > best_similarity and matcher.ratio() > best_similarity:
            best, best_similarity = word, matcher.ratio()
    return best


@cache
def _words_by_sound() -> dict[str, str]:
    """Map each sound to its most common word."""
    words = {_sound(sound): word for sound, word in LYRIC_WORDS.items()}
    for word, _ in sorted(ttc.word_freqs(), key=_count, reverse=True)[:COMMON_WORDS]:
        if re.fullmatch(r"[\u0e01-\u0e4e]{2,}", word):
            words.setdefault(_sound(romanize(word, engine="royin")), word)
    return words


def _count(word_count: tuple[str, int]) -> int:
    return word_count[1]


def _sound(word: str) -> str:
    for spelling, shared in SPELLINGS:
        word = word.replace(spelling, shared)
    return word
