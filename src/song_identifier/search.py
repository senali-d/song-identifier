"""Find songs from words, through YouTube's search. It needs no key."""

import logging
import re
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from itertools import zip_longest
from typing import Any
from urllib.parse import quote

import httpx
import yt_dlp
from yt_dlp.utils import YoutubeDLError

from .recognition import song_name
from .thai import to_thai

logger = logging.getLogger(__name__)

SONG_RESULTS = 5
AGREEING_RESULTS = 3
VIDEO_RESULTS = 3
THAI = re.compile(r"[\u0e01-\u0e4e]")
EMOJI = "\U0001f000-\U0001faff\u2600-\u27bf"


class Source(StrEnum):
    HEARD = "heard"
    CAPTION = "caption"
    VIDEO_SEARCH = "video_search"


@dataclass(frozen=True)
class Suggestion:
    title: str
    artist: str | None
    link: str
    source: Source


def suggest_song(words: str, source: Source, client: httpx.Client) -> Suggestion | None:
    """Return the song that most of the top results agree on, if there is one.

    The search always returns something. Results for words that it does not understand are
    unrelated to each other, so agreement is what separates an answer from noise.
    """
    results = _search(f"https://music.youtube.com/search?q={quote(words)}#songs", SONG_RESULTS)
    names = Counter(song_name(result["title"]) for result in results)
    if not names:
        return None
    name, count = names.most_common(1)[0]
    if count < AGREEING_RESULTS:
        return None
    best = next(result for result in results if song_name(result["title"]) == name)
    link = f"https://www.youtube.com/watch?v={best['id']}"
    return Suggestion(best["title"], _artist(link, client), link, source)


def suggest_videos(words: str) -> list[Suggestion]:
    """Return ordinary video results. They tolerate misheard words but can be unrelated.

    YouTube understands most languages typed by ear in English letters, but not Thai. Then it
    finds too little, or Thai videos that do not fit, so the words are searched in Thai as well.
    """
    videos = _videos(words)
    if len(videos) == VIDEO_RESULTS and not any(THAI.search(video.title) for video in videos):
        return videos
    thai = to_thai(words)
    if not thai:
        return videos
    # The added word means "song".
    turns = zip_longest(_videos(f"{thai} เพลง"), videos)
    return list({video.link: video for turn in turns for video in turn if video}.values())


def _videos(words: str) -> list[Suggestion]:
    return [
        Suggestion(
            result["title"],
            result.get("channel"),
            f"https://www.youtube.com/watch?v={result['id']}",
            Source.VIDEO_SEARCH,
        )
        for result in _search(f"ytsearch{VIDEO_RESULTS}:{words}", VIDEO_RESULTS)
    ]


def caption_words(title: str, uploader: str | None) -> str:
    """Return the first phrase of a post's title, without its author, hashtags and emoji."""
    text = title.removeprefix(f"{uploader} - ") if uploader else title
    text = re.sub(r"(https?://|[#@])\S+", "", text).strip()
    phrases = re.split(rf"\s{{2,}}|[{EMOJI}]+", text)
    return next((phrase.strip() for phrase in phrases if phrase.strip()), "")


def _search(query: str, limit: int) -> list[dict[str, Any]]:
    options = {
        "extract_flat": True,
        "playlist_items": f"1:{limit}",
        # Forces IPv4, for the reason given in media.py.
        "source_address": "0.0.0.0",  # noqa: S104 - an outgoing source address, not a listener
        "socket_timeout": 10,
        "extractor_retries": 1,
        "logger": logging.getLogger("yt_dlp"),
    }
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            entries = list(ydl.extract_info(query, download=False).get("entries") or [])
    except YoutubeDLError as error:
        logger.warning("Song search failed: %s", type(error).__name__)
        return []
    return [entry for entry in entries if entry.get("id") and entry.get("title")]


def _artist(link: str, client: httpx.Client) -> str | None:
    """Song results leave out the artist. The channel of a song is named "<artist> - Topic"."""
    try:
        response = client.get(
            "https://www.youtube.com/oembed", params={"url": link, "format": "json"}
        )
        return response.json()["author_name"].removesuffix(" - Topic")
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as error:
        logger.warning("Artist lookup failed: %s", type(error).__name__)
        return None
