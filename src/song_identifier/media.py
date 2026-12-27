"""Download a video's audio with yt-dlp and cut short samples from it with ffmpeg."""

import ipaddress
import logging
import re
import socket
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import imageio_ffmpeg
import yt_dlp
from yt_dlp.networking.exceptions import TransportError
from yt_dlp.utils import DownloadError, ExtractorError, UnsupportedError, YoutubeDLError

from .errors import ErrorCode, IdentifyError

logger = logging.getLogger(__name__)

MAX_VIDEO_SECONDS = 60 * 60
MAX_DOWNLOAD_BYTES = 300 * 1024 * 1024
MAX_DOWNLOAD_SECONDS = 3 * 60
SAMPLE_SECONDS = 12
SHORT_MEDIA_SECONDS = 40
FFMPEG_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class Download:
    path: Path
    title: str
    uploader: str | None


@dataclass(frozen=True)
class Video:
    title: str
    uploader: str | None = None
    duration: float | None = None
    captions: dict[str, str] = field(default_factory=dict)
    automatic_captions: dict[str, str] = field(default_factory=dict)


def download_audio(url: str, directory: Path) -> Download:
    _reject_unsafe_url(url)
    try:
        with yt_dlp.YoutubeDL(_ytdlp_options(directory)) as ydl:
            info = ydl.extract_info(url, download=False)
            _reject_unsuitable_video(info)
            info = ydl.process_ie_result(info, download=True)
    except YoutubeDLError as error:
        raise IdentifyError(_classify(error)) from error
    return Download(
        path=Path(info["requested_downloads"][0]["filepath"]),
        title=info["title"],
        uploader=info.get("uploader"),
    )


def read_video(url: str) -> Video:
    """Read a video's details and where its captions are, without downloading it."""
    _reject_unsafe_url(url)
    try:
        with yt_dlp.YoutubeDL(_ytdlp_options(Path())) as ydl:
            info = ydl.extract_info(url, download=False)
    except YoutubeDLError as error:
        raise IdentifyError(_classify(error)) from error
    if info.get("_type", "video") != "video":
        raise IdentifyError(ErrorCode.NOT_SINGLE_VIDEO)
    automatic = _caption_urls(info.get("automatic_captions"))
    return Video(
        title=info["title"],
        uploader=info.get("uploader"),
        duration=info.get("duration"),
        captions=_caption_urls(info.get("subtitles")),
        # The others are machine translations of this one.
        automatic_captions={k: url for k, url in automatic.items() if k.endswith("-orig")},
    )


def _caption_urls(captions: dict[str, list[dict[str, Any]]] | None) -> dict[str, str]:
    return {
        language: track["url"]
        for language, tracks in (captions or {}).items()
        for track in tracks
        if track.get("ext") == "json3"
    }


def cut_samples(media: Path) -> Iterator[bytes]:
    """Yield short mp3 clips from across the media, cutting each one only when asked for."""
    has_audio = False
    for offset in _sample_offsets(_duration(media)):
        if clip := _cut_clip(media, offset):
            has_audio = True
            yield clip
    if not has_audio:
        raise IdentifyError(ErrorCode.NO_AUDIO)


def _reject_unsafe_url(url: str) -> None:
    """Keep user input from steering yt-dlp to this machine or its private network.

    Leaving out the generic extractor is not enough. Some site extractors, such as Mediasite,
    accept any host, and yt-dlp reads internal options from "smuggled" URL data.
    """
    if "__youtubedl_smuggle" in url:
        raise IdentifyError(ErrorCode.INVALID_URL)
    try:
        addresses = socket.getaddrinfo(urlsplit(url).hostname, None)
    except (OSError, UnicodeError):
        return  # Nothing to protect: yt-dlp cannot reach the host either and reports why.
    if not all(ipaddress.ip_address(address[4][0]).is_global for address in addresses):
        raise IdentifyError(ErrorCode.UNSUPPORTED_SITE)


def _ytdlp_options(directory: Path) -> dict[str, Any]:
    return {
        # "generic" fetches any URL. The others only exist to refuse known sites, such as Spotify.
        "allowed_extractors": ["default", "-(generic|drm|piracy|liability)"],
        "format": "bestaudio/best[height<=480]/worst/worst*",
        "outtmpl": str(directory / "media.%(ext)s"),
        "noplaylist": True,
        # Real playlists are rejected, so look at one entry and do not resolve it.
        "extract_flat": "in_playlist",
        "playlist_items": "1",
        # Binding to an IPv4 address forces IPv4. On networks that silently drop IPv6, yt-dlp
        # otherwise waits for a timeout on every connection (4 minutes instead of 4 seconds).
        "source_address": "0.0.0.0",  # noqa: S104 - an outgoing source address, not a listener
        "js_runtimes": {"deno": {}, "node": {}},
        "ffmpeg_location": imageio_ffmpeg.get_ffmpeg_exe(),
        "fixup": "never",
        "socket_timeout": 15,
        "retries": 2,
        "fragment_retries": 2,
        "extractor_retries": 1,
        "progress_hooks": [_download_limiter()],
        "noprogress": True,
        "logger": logging.getLogger("yt_dlp"),
    }


def _download_limiter() -> Callable[[dict[str, Any]], None]:
    deadline = time.monotonic() + MAX_DOWNLOAD_SECONDS

    def check(progress: dict[str, Any]) -> None:
        size = max(progress.get("downloaded_bytes") or 0, progress.get("total_bytes") or 0)
        if size > MAX_DOWNLOAD_BYTES:
            raise IdentifyError(ErrorCode.TOO_LARGE)
        if time.monotonic() > deadline:
            raise IdentifyError(ErrorCode.DOWNLOAD_FAILED)

    return check


def _reject_unsuitable_video(info: dict[str, Any]) -> None:
    if info.get("_type", "video") != "video":
        raise IdentifyError(ErrorCode.NOT_SINGLE_VIDEO)
    if info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        raise IdentifyError(ErrorCode.LIVE_STREAM)
    if (info.get("duration") or 0) > MAX_VIDEO_SECONDS:
        raise IdentifyError(ErrorCode.TOO_LONG)


def _classify(error: YoutubeDLError) -> ErrorCode:
    cause = error.exc_info[1] if isinstance(error, DownloadError) and error.exc_info else error
    if isinstance(cause, UnsupportedError) or "No suitable extractor" in str(error):
        return ErrorCode.UNSUPPORTED_SITE
    if (
        isinstance(cause, ExtractorError)
        and cause.expected
        and not isinstance(cause.cause, TransportError)
    ):
        return ErrorCode.VIDEO_UNAVAILABLE
    return ErrorCode.DOWNLOAD_FAILED


def _sample_offsets(duration: float) -> list[float]:
    last_start = duration - SAMPLE_SECONDS
    if last_start <= 0:
        return [0]
    if duration < SHORT_MEDIA_SECONDS:
        return [0, last_start]
    return [last_start * 0.25, last_start * 0.5, last_start * 0.75]


def _duration(media: Path) -> float:
    """Read the duration from the file, because sites can leave it out or get it wrong.

    ffmpeg prints it to stderr. ffprobe is not part of the imageio-ffmpeg bundle.
    """
    report = _ffmpeg("-i", str(media)).stderr.decode(errors="replace")
    match = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", report)
    if not match:
        return 0
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _cut_clip(media: Path, offset: float) -> bytes:
    """Return the clip as mp3, or nothing if there is no audio at that point."""
    source = ["-ss", f"{offset:.2f}", "-t", str(SAMPLE_SECONDS), "-i", str(media)]
    encoding = ["-vn", "-ac", "1", "-ar", "44100", "-b:a", "128k"]
    # Without the ID3 header, a clip with no audio is empty output.
    output = ["-id3v2_version", "0", "-f", "mp3", "pipe:1"]
    result = _ffmpeg("-v", "error", *source, *encoding, *output)
    if result.returncode != 0:
        logger.warning("ffmpeg failed: %s", result.stderr.decode(errors="replace").strip())
    return result.stdout


def _ffmpeg(*arguments: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(  # noqa: S603 - fixed program, no shell
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-nostdin", *arguments],
        capture_output=True,
        timeout=FFMPEG_TIMEOUT_SECONDS,
        check=False,
    )
