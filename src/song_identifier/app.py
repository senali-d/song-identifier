import os
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, HttpUrl

from .errors import ErrorCode, IdentifyError
from .lyrics import Lyrics, find_lyrics
from .media import Video, cut_samples, download_audio, read_video
from .recognition import Song, find_song
from .search import Source, Suggestion, caption_words, suggest_song, suggest_videos

load_dotenv()

app = FastAPI(title="Song identifier")


MAX_HEARD_LENGTH = 200


class IdentifyRequest(BaseModel):
    url: HttpUrl | None = None
    heard: str = ""


@dataclass(frozen=True)
class Identification:
    song: Song | None
    confirmed: bool
    suggestions: list[Suggestion]
    video_title: str | None


def http_client() -> Iterator[httpx.Client]:
    # Forces IPv4, for the reason given in media.py.
    transport = httpx.HTTPTransport(local_address="0.0.0.0")  # noqa: S104
    with httpx.Client(timeout=20, transport=transport) as client:
        yield client


@app.post("/api/identify")
def identify(
    request: IdentifyRequest, client: Annotated[httpx.Client, Depends(http_client)]
) -> Identification:
    """Use the video's sound and caption, the words that the user heard, or all of them."""
    heard = " ".join(request.heard.split())[:MAX_HEARD_LENGTH]
    if request.url:
        return _identify_video(str(request.url), heard, client)
    if heard:
        return _identify_words(heard, client)
    raise IdentifyError(ErrorCode.NOTHING_TO_SEARCH)


def _identify_words(heard: str, client: httpx.Client) -> Identification:
    suggestions = _suggest(heard, Source.HEARD, client) or suggest_videos(heard)
    if not suggestions:
        raise IdentifyError(ErrorCode.WORDS_NOT_FOUND)
    return Identification(song=None, confirmed=False, suggestions=suggestions, video_title=None)


def _identify_video(url: str, heard: str, client: httpx.Client) -> Identification:
    token = os.environ.get("AUDD_API_TOKEN") or "test"
    with tempfile.TemporaryDirectory(prefix="song-identifier-") as directory:
        download = download_audio(url, Path(directory))
        suggestions = _suggest(heard, Source.HEARD, client)
        clues = [download.title, *(suggestion.title for suggestion in suggestions)]
        match, failure = None, None
        try:
            match = find_song(cut_samples(download.path), clues, client, token)
        except IdentifyError as error:
            failure = error

    confirmed = match is not None and match.confirmed
    if not confirmed and not suggestions:
        caption = caption_words(download.title, download.uploader)
        suggestions = _suggest(caption, Source.CAPTION, client)
        if not suggestions and heard:
            suggestions = suggest_videos(heard)
    if failure and not suggestions:
        raise failure
    return Identification(
        song=match.song if match else None,
        confirmed=confirmed,
        suggestions=suggestions,
        video_title=download.title,
    )


def _suggest(words: str, source: Source, client: httpx.Client) -> list[Suggestion]:
    suggestion = suggest_song(words, source, client) if words else None
    return [suggestion] if suggestion else []


class LyricsRequest(BaseModel):
    """A video, or a song whose name is already known."""

    url: HttpUrl | None = None
    title: str = ""
    artist: str = ""


@app.post("/api/lyrics")
def lyrics(request: LyricsRequest, client: Annotated[httpx.Client, Depends(http_client)]) -> Lyrics:
    if request.url:
        return find_lyrics(read_video(str(request.url)), client)
    if not request.title:
        raise IdentifyError(ErrorCode.INVALID_URL)
    return find_lyrics(Video(f"{request.artist} - {request.title}"), client)


@app.exception_handler(IdentifyError)
def show_identify_error(_: Request, error: IdentifyError) -> JSONResponse:
    return _error_response(error.code)


@app.exception_handler(RequestValidationError)
def show_invalid_request(_: Request, __: RequestValidationError) -> JSONResponse:
    return _error_response(ErrorCode.INVALID_URL)


def _error_response(code: ErrorCode) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code.name.lower(), "message": code.message}}, status_code=code.status
    )


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
