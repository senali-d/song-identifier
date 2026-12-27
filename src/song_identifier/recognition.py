"""Song recognition through the AudD API (https://docs.audd.io)."""

import logging
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from .errors import ErrorCode, IdentifyError

logger = logging.getLogger(__name__)

AUDD_URL = "https://api.audd.io/"

# Bad token (900, 903), no token or limit reached (901), quota reached (902), rate limit (611).
TOKEN_OR_QUOTA_ERRORS = {611, 900, 901, 902, 903}
# AudD could not fingerprint the clip, usually because it holds too little sound.
FINGERPRINT_ERROR = 300


@dataclass(frozen=True)
class Song:
    title: str
    artist: str | None
    album: str | None
    release_date: str | None
    link: str | None


@dataclass(frozen=True)
class Match:
    song: Song
    confirmed: bool


def find_song(
    samples: Iterable[bytes], clues: list[str], client: httpx.Client, token: str
) -> Match:
    """Return the best supported match, using as few AudD requests as it can.

    AudD can answer with a DJ mix or parody that contains the song, and nothing in that answer
    shows it is wrong. A match is confirmed only when a clue, such as the video's title, names it
    or a second sample agrees on it. Sampling goes on until a confirmed match has an artist and
    a page.
    """
    songs: list[Song] = []
    for sample in samples:
        try:
            song = _recognize(sample, client, token)
        except IdentifyError:
            if songs:
                break
            raise
        if song:
            songs.append(song)
            best = _best_match(songs, clues)
            if best.confirmed and best.song.artist and best.song.link:
                break
    if not songs:
        raise IdentifyError(ErrorCode.NO_MATCH)
    return _best_match(songs, clues)


def _best_match(songs: list[Song], clues: list[str]) -> Match:
    votes = Counter(song_name(song.title) for song in songs)
    clue_words = [f" {words_of(clue)} " for clue in clues]

    def named_in_a_clue(song: Song) -> bool:
        return any(f" {song_name(song.title)} " in words for words in clue_words)

    best = max(
        songs,
        key=lambda song: (
            named_in_a_clue(song),
            votes[song_name(song.title)],
            song.link is not None,
            song.artist is not None,
        ),
    )
    return Match(best, named_in_a_clue(best) or votes[song_name(best.title)] > 1)


def song_name(title: str) -> str:
    """Return the title's words without a version note, such as "(2022 Remaster)"."""
    version_note = r"(?<=\S)\s*[(\[].*?[)\]]|\s+-\s+[^-]*\bremaster(ed)?\b.*"
    return words_of(re.sub(version_note, "", title, flags=re.IGNORECASE))


def words_of(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", "", text.casefold()).split()) or text.casefold()


def _recognize(sample: bytes, client: httpx.Client, token: str) -> Song | None:
    try:
        response = client.post(
            AUDD_URL,
            data={"api_token": token},
            files={"file": ("sample.mp3", sample, "audio/mpeg")},
        )
        body = response.json()
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("AudD request failed: %s", type(error).__name__)
        raise IdentifyError(ErrorCode.PROVIDER_ERROR) from error
    return _parse_response(body)


def _parse_response(body: object) -> Song | None:
    match body:
        case {"status": "success", "result": None | []}:
            return None
        case {"status": "success", "result": {"title": str(title), **details}} if title.strip():
            artist = _text(details.get("artist"))
            return Song(
                title=title.strip(),
                # AudD's placeholder for compilation albums. It does not name the performer.
                artist=None if artist and artist.lower() == "various artists" else artist,
                album=_text(details.get("album")),
                release_date=_text(details.get("release_date")),
                link=_song_link(_text(details.get("song_link"))),
            )
        case {"status": "error", "error": {"error_code": code}}:
            # Only the code is logged: AudD error bodies can echo the request, token included.
            logger.warning("AudD returned error %s", code)
            if code == FINGERPRINT_ERROR:
                return None
            if code in TOKEN_OR_QUOTA_ERRORS:
                raise IdentifyError(ErrorCode.PROVIDER_LIMIT)
            raise IdentifyError(ErrorCode.PROVIDER_ERROR)
        case _:
            logger.warning("AudD returned an unexpected response")
            raise IdentifyError(ErrorCode.PROVIDER_ERROR)


def _text(value: object) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def _song_link(link: str | None) -> str | None:
    """Drop the bare "https://lis.tn/" that AudD sends when it has no page for the song."""
    if link is None:
        return None
    parts = urlsplit(link)
    return link if parts.scheme in ("http", "https") and parts.path.strip("/") else None
