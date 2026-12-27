"""Find a song's lyrics, from LRCLIB (https://lrclib.net) or from the video's captions."""

import logging
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import httpx

from .english_letters import script, to_english_letters
from .errors import ErrorCode, IdentifyError
from .media import Video
from .recognition import song_name, words_of

logger = logging.getLogger(__name__)

LRCLIB_URL = "https://lrclib.net/api/search"
MAX_QUERIES = 6
# Seconds. Recordings of one song differ a little, and different songs rarely come this close.
MAX_LENGTH_DIFFERENCE = 20
MIN_ARTISTS = 3
NOTES = (
    r"\b(official|music|lyrics?|lyrical|video|audio|song|full|with|hd|4k|mv|m/v|karaoke|cover"
    r"|remaster(ed)?)\b"
)


class LyricsSource(StrEnum):
    LRCLIB = "lrclib"
    CAPTIONS = "captions"
    AUTOMATIC_CAPTIONS = "automatic_captions"


@dataclass(frozen=True)
class Lyrics:
    title: str
    artist: str | None
    source: LyricsSource | None
    lines: list[str]
    english_letters: list[str] | None
    meaning: list[str] | None


def find_lyrics(video: Video, client: httpx.Client) -> Lyrics:
    english = _first_caption(video.captions, client, lambda language: language.startswith("en"))
    original = _first_caption(
        video.captions, client, lambda language: not language.startswith("en")
    )
    title, artist, lines, source = video.title, None, [], None
    if found := _search_lrclib(video, client):
        title, artist, source = found["trackName"], found.get("artistName"), LyricsSource.LRCLIB
        lines = _tidy(found["plainLyrics"].splitlines())
    elif script(video.title) and original and script("".join(original)) == script(video.title):
        lines, source = original, LyricsSource.CAPTIONS
    elif automatic := _automatic_captions(video, client):
        lines, source = automatic, LyricsSource.AUTOMATIC_CAPTIONS
    elif english:
        source = LyricsSource.CAPTIONS
    foreign = not lines or script("".join(lines))
    return Lyrics(
        title=title,
        artist=artist,
        source=source,
        lines=lines,
        english_letters=to_english_letters(lines),
        meaning=english if foreign else None,
    )


def _search_lrclib(video: Video, client: httpx.Client) -> dict[str, Any] | None:
    title_words = f" {words_of(f'{video.title} {video.uploader or ""}')} "

    def named(entry: dict[str, Any]) -> bool:
        name = song_name(entry.get("trackName") or "")
        return bool(entry.get("plainLyrics")) and bool(name) and f" {name} " in title_words

    def by_artist(entry: dict[str, Any]) -> bool:
        artist = words_of(entry.get("artistName") or "")
        return bool(artist) and f" {artist} " in title_words

    def length_difference(entry: dict[str, Any]) -> float:
        return abs((entry.get("duration") or 0) - (video.duration or 0))

    def rank(entry: dict[str, Any]) -> tuple[bool, bool, float]:
        in_own_script = script(entry["plainLyrics"]) is not None
        return in_own_script, by_artist(entry), -length_difference(entry)

    for query in _queries(video.title):
        try:
            response = client.get(LRCLIB_URL, params={"q": query})
            entries = [entry for entry in response.raise_for_status().json() if named(entry)]
        except (httpx.HTTPError, ValueError, TypeError, AttributeError) as error:
            logger.warning("Lyrics search failed: %s", type(error).__name__)
            raise IdentifyError(ErrorCode.LYRICS_FAILED) from error
        # A name alone is weak evidence, because different songs share names.
        fitting = [
            entry
            for entry in entries
            if by_artist(entry) or length_difference(entry) <= MAX_LENGTH_DIFFERENCE
        ]
        if fitting := fitting or _often_recorded(entries):
            return max(fitting, key=rank)
    return None


def _often_recorded(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the entries of a song that several artists recorded, known by its first line."""
    artists: dict[str, set[str]] = {}
    for entry in entries:
        artists.setdefault(_first_line(entry), set()).add(entry.get("artistName") or "")
    line = max(artists, key=lambda first_line: len(artists[first_line]), default="")
    if len(artists.get(line, ())) < MIN_ARTISTS:
        return []
    return [entry for entry in entries if _first_line(entry) == line]


def _first_line(entry: dict[str, Any]) -> str:
    return words_of(entry["plainLyrics"].strip().split("\n")[0])


def _queries(title: str) -> list[str]:
    """Return the start of the title, then each of its parts, without notes such as "4K"."""
    # Titles often give a song's name twice, in Latin letters and in the song's own script.
    title = re.sub(r"(?<=[a-z])\s+(?=[^\W\d_a-z])", " | ", title, flags=re.IGNORECASE | re.ASCII)
    parts = re.split(r"[()\[\]【】|:\"“”]|\s[-–~]\s|\s{2,}|(?<!\w)['‘]|['’](?!\w)", title)  # noqa: RUF001
    raw = [part.strip() for part in parts if words_of(part).strip()]
    parts = [" ".join(re.sub(NOTES, " ", part, flags=re.IGNORECASE).split()) for part in raw]
    parts = [part for part in parts if words_of(part).strip()]
    # The second one is for songs that are named like a note, such as "Music".
    queries = [" ".join(parts[:2]), " ".join(raw[:2]), *parts]
    return [query for query in dict.fromkeys(queries) if query][:MAX_QUERIES]


def _automatic_captions(video: Video, client: httpx.Client) -> list[str] | None:
    """Return captions made by speech recognition, unless it took the song for another language."""
    lines = _first_caption(video.automatic_captions, client, lambda _: True)
    if lines and script("".join(lines)) == script(video.title):
        return lines
    return None


def _first_caption(captions: dict[str, str], client: httpx.Client, wanted: Any) -> list[str] | None:
    url = next((url for language, url in captions.items() if wanted(language)), None)
    if not url:
        return None
    try:
        events = client.get(url).raise_for_status().json()["events"]
        texts = [
            "".join(part.get("utf8", "") for part in event.get("segs", [])) for event in events
        ]
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as error:
        logger.warning("Captions could not be read: %s", type(error).__name__)
        return None
    lines = [re.sub(r"[♪♫]|\[[^\]]*\]", "", " ".join(text.split())).strip() for text in texts]
    return [line for line in lines if line] or None


def _tidy(lines: list[str]) -> list[str]:
    """Keep one empty line between verses."""
    lines = [line.strip() for line in lines]
    return [line for i, line in enumerate(lines) if line or (i and lines[i - 1])]
