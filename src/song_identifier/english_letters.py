"""Write lyrics in English letters, close to how people type them."""

import re
import unicodedata
from functools import cache
from itertools import zip_longest

import cutlet
import uroman
from pythainlp.tokenize import word_tokenize
from pythainlp.transliterate import romanize

from .thai import LYRIC_WORDS

SINHALA_CONSONANTS = {
    "ක": "k",
    "ඛ": "kh",
    "ග": "g",
    "ඝ": "gh",
    "ඞ": "ng",
    "ඟ": "ng",
    "ච": "ch",
    "ඡ": "ch",
    "ජ": "j",
    "ඣ": "jh",
    "ඤ": "n",
    "ඥ": "gn",
    "ඦ": "nj",
    "ට": "t",
    "ඨ": "t",
    "ඩ": "d",
    "ඪ": "d",
    "ණ": "n",
    "ඬ": "nd",
    "ත": "th",
    "ථ": "th",
    "ද": "d",
    "ධ": "dh",
    "න": "n",
    "ඳ": "nd",
    "ප": "p",
    "ඵ": "ph",
    "බ": "b",
    "භ": "bh",
    "ම": "m",
    "ඹ": "mb",
    "ය": "y",
    "ර": "r",
    "ල": "l",
    "ව": "w",
    "ශ": "sh",
    "ෂ": "sh",
    "ස": "s",
    "හ": "h",
    "ළ": "l",
    "ෆ": "f",
}
SINHALA_VOWELS = {
    "අ": "a",
    "ආ": "aa",
    "ඇ": "ae",
    "ඈ": "ae",
    "ඉ": "i",
    "ඊ": "ee",
    "උ": "u",
    "ඌ": "oo",
    "ඍ": "ru",
    "එ": "e",
    "ඒ": "e",
    "ඓ": "ai",
    "ඔ": "o",
    "ඕ": "o",
    "ඖ": "au",
}
# Written as codes because a sign without its consonant is unreadable. The first is "no vowel".
SINHALA_VOWEL_SIGNS = {
    "\u0dca": "",
    "\u0dcf": "aa",
    "\u0dd0": "ae",
    "\u0dd1": "ae",
    "\u0dd2": "i",
    "\u0dd3": "ee",
    "\u0dd4": "u",
    "\u0dd6": "oo",
    "\u0dd8": "ru",
    "\u0dd9": "e",
    "\u0dda": "e",
    "\u0ddb": "ai",
    "\u0ddc": "o",
    "\u0ddd": "o",
    "\u0dde": "au",
    "\u0df2": "ru",
}
# The nasal and breath marks, and two invisible joiners.
SINHALA_OTHER = {"\u0d82": "n", "\u0d83": "h", "\u200d": "", "\u200c": ""}


def script(text: str) -> str | None:
    """Return the script of the first letter that is not Latin, such as "SINHALA"."""
    for character in text:
        if character.isalpha():
            name = unicodedata.name(character, "").split(" ")[0]
            if name not in ("", "LATIN", "FEMININE", "MASCULINE", "FULLWIDTH"):
                return name
    return None


def to_english_letters(lines: list[str]) -> list[str] | None:
    """Return the lines in English letters, or nothing if they already are."""
    text = "\n".join(lines)
    match script(text):
        case None:
            return None
        case "SINHALA":
            return [_sinhala(line) for line in lines]
        case "THAI":
            return [_thai(line) for line in lines]
    # Japanese also has Chinese characters, which the general romanizer would read as Chinese.
    if re.search(r"[\u3040-\u30ff]", text):
        return [_japanese_reader().romaji(line) for line in lines]
    # Chinese has no spaces between words, so each character gets its own syllable.
    spaced = [re.sub(r"([\u4e00-\u9fff])", r"\1 ", line) for line in lines]
    return [_romanizer().romanize_string(line).strip() for line in spaced]


def _sinhala(line: str) -> str:
    # Composed form keeps each vowel sign in one character.
    line = unicodedata.normalize("NFC", line)
    letters = []
    for character, following in zip_longest(line, line[1:]):
        if character in SINHALA_CONSONANTS:
            vowel = "" if following in SINHALA_VOWEL_SIGNS else "a"
            letters.append(SINHALA_CONSONANTS[character] + vowel)
        else:
            sounds = SINHALA_VOWELS | SINHALA_VOWEL_SIGNS | SINHALA_OTHER
            letters.append(sounds.get(character, character))
    return "".join(letters)


def _thai(line: str) -> str:
    misread = {word: sound for sound, word in LYRIC_WORDS.items()}
    words = word_tokenize(line, keep_whitespace=False)
    sounds = " ".join(misread.get(word) or romanize(word, engine="royin") for word in words)
    # The romanizer leaves marks that it does not understand.
    return re.sub(r"[\u0e00-\u0e7f]", "", sounds)


@cache
def _japanese_reader() -> cutlet.Cutlet:
    reader = cutlet.Cutlet()
    # Off, it writes English loan words by their sound, as they are sung.
    reader.use_foreign_spelling = False
    return reader


@cache
def _romanizer() -> uroman.Uroman:
    return uroman.Uroman()
