"""Fakes for the outside systems: a video site, DNS and AudD. yt-dlp and ffmpeg are real."""

import re
import socket
import subprocess
import threading
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx
import imageio_ffmpeg
import pytest
import yt_dlp
from fastapi.testclient import TestClient
from yt_dlp.extractor.common import InfoExtractor

from song_identifier.app import app, http_client


class VideoSite:
    """https://videos.example, holding the pages that a test publishes."""

    def __init__(self, media_root: Path) -> None:
        self.media_root = media_root
        self.media_url = ""
        self.media_requests: list[str] = []
        self.pages: dict[str, dict[str, Any] | Exception] = {}
        self.search_results: dict[str, list[str]] = {}

    def publish(self, seconds: int = 60, frequency: str = "440", **metadata: Any) -> str:
        """Publish a video whose sound is a sine tone. The frequency can depend on the time t."""
        name = f"tone{len(self.pages)}.mp3"
        tone = f"aevalsrc='sin(2*PI*t*({frequency}))':s=44100:d={seconds}"
        run_ffmpeg("-f", "lavfi", "-i", tone, str(self.media_root / name))
        return self.publish_file(name, **metadata)

    def publish_file(self, name: str, **metadata: Any) -> str:
        return self.publish_page(
            {"title": "Holiday video", "url": f"{self.media_url}/{name}"} | metadata
        )

    def publish_page(self, page: dict[str, Any] | Exception) -> str:
        page_id = f"page{len(self.pages)}"
        self.pages[page_id] = page
        return f"https://videos.example/{page_id}"


class Audd:
    """AudD's HTTP API. It sends the queued replies and records what it receives."""

    def __init__(self) -> None:
        self.replies: list[httpx.Response | Exception] = []
        self.requests: list[httpx.Request] = []
        self.lyrics: dict[str, httpx.Response] = {}
        self.captions: dict[str, httpx.Response] = {}

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "lrclib.net":
            return self.lyrics.get(request.url.params["q"], httpx.Response(200, json=[]))
        if request.url.host == "captions.example":
            return self.captions[request.url.path]
        if request.url.host == "www.youtube.com":
            return httpx.Response(200, json={"author_name": "Yodruk Salakjai - Topic"})
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def will_find(self, *results: dict[str, Any] | None) -> None:
        self.replies += [
            httpx.Response(200, json={"status": "success", "result": result}) for result in results
        ]

    def will_fail(self, code: int, message: str = "Something went wrong") -> None:
        error = {"error_code": code, "error_message": message}
        self.replies.append(httpx.Response(200, json={"status": "error", "error": error}))


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[VideoSite]:
    site = VideoSite(tmp_path)

    class MediaHandler(SimpleHTTPRequestHandler):
        def log_request(self, *_: object) -> None:
            site.media_requests.append(self.path)

    class VideosExampleIE(InfoExtractor):
        _VALID_URL = r"https://videos\.example/(?P<id>\w+)"

        def _real_extract(self, url: str) -> dict[str, Any]:
            page_id = self._match_id(url)
            page = site.pages[page_id]
            if isinstance(page, Exception):
                raise page
            return {"id": page_id} | page

    class YoutubeDLWithSite(yt_dlp.YoutubeDL):
        def __init__(self, params: dict[str, Any]) -> None:
            super().__init__(params)
            self.add_info_extractor(VideosExampleIE())

        def extract_info(self, url: str, *args: Any, **kwargs: Any) -> Any:
            """Answer YouTube searches from the results that the test set. Others find nothing."""
            music = re.fullmatch(r"https://music\.youtube\.com/search\?q=(.*)#songs", url)
            videos = re.fullmatch(r"ytsearch\d+:(.*)", url)
            if not music and not videos:
                return super().extract_info(url, *args, **kwargs)
            key = f"songs: {unquote(music[1])}" if music else f"videos: {videos[1]}"
            titles = site.search_results.get(key, [])
            return {
                "entries": [
                    {"id": f"id{i}" if music else title, "title": title, "channel": "Some channel"}
                    for i, title in enumerate(titles)
                ]
            }

    monkeypatch.setattr(yt_dlp, "YoutubeDL", YoutubeDLWithSite)
    handler = partial(MediaHandler, directory=tmp_path)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        site.media_url = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, args=[0.01], daemon=True).start()
        yield site
        server.shutdown()


@pytest.fixture
def audd() -> Audd:
    return Audd()


@pytest.fixture
def client(site: VideoSite, audd: Audd, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("AUDD_API_TOKEN", "secret-token")
    monkeypatch.setattr(socket, "getaddrinfo", partial(resolve_offline, socket.getaddrinfo))
    app.dependency_overrides[http_client] = lambda: httpx.Client(
        transport=httpx.MockTransport(audd.handle)
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def resolve_offline(getaddrinfo: Any, host: str, *args: Any, **kwargs: Any) -> Any:
    """Resolve intranet names to a private address and other names to a public one."""
    if host.endswith(".internal"):
        host = "10.0.0.5"
    elif not host[0].isdigit():
        host = "8.8.8.8"
    return getaddrinfo(host, *args, **kwargs)


def run_ffmpeg(*arguments: str, stdin: bytes | None = None) -> bytes:
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", *arguments]
    return subprocess.run(command, input=stdin, capture_output=True, check=True).stdout
