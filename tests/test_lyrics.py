from typing import Any

import httpx
import httpx2
import pytest
from conftest import Audd, VideoSite
from fastapi.testclient import TestClient


def get_lyrics(client: TestClient, url: str) -> httpx2.Response:
    return client.post("/api/lyrics", json={"url": url})


def entry(track: str, artist: str, lyrics: str, duration: int = 200) -> dict[str, Any]:
    return {"trackName": track, "artistName": artist, "plainLyrics": lyrics, "duration": duration}


def found(*entries: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json=list(entries))


def caption(audd: Audd, language: str, *lines: str) -> dict[str, Any]:
    """Publish a caption file and return how a video refers to it."""
    path = f"/{language}"
    events = [{"segs": [{"utf8": line}]} for line in lines]
    audd.captions[path] = httpx.Response(200, json={"events": events})
    return {language: [{"ext": "json3", "url": f"https://captions.example{path}"}]}


@pytest.mark.parametrize(
    ("original", "english_letters"),
    [
        ("මැණිකේ මගේ හිතේ", "maenike mage hithe"),
        ("ශ්\u200dරී ලංකාව", "shree lankaawa"),
        ("สามสิบยัง", "samsip yang"),
        ("보고 싶다", "bogo sipda"),
        ("夢ならば", "Yume naraba"),
        ("月亮代表", "yue liang dai biao"),
        ("катюша", "katyusha"),
    ],
)
def test_lyrics_in_english_letters(
    client: TestClient, site: VideoSite, audd: Audd, original: str, english_letters: str
) -> None:
    audd.lyrics["Singer Song"] = found(entry("Song", "Singer", f"{original}\n\n{original}"))

    body = get_lyrics(client, site.publish(title="Singer - Song (Official Video)")).json()

    assert (body["title"], body["artist"], body["source"]) == ("Song", "Singer", "lrclib")
    assert body["lines"] == [original, "", original]
    assert [" ".join(line.split()) for line in body["english_letters"]] == [
        english_letters,
        "",
        english_letters,
    ]


def test_english_lyrics_need_no_conversion(client: TestClient, site: VideoSite, audd: Audd) -> None:
    audd.lyrics["Singer Song"] = found(entry("Song", "Singer", "Hello"))

    body = get_lyrics(client, site.publish(title="Singer - Song")).json()

    assert (body["lines"], body["english_letters"], body["meaning"]) == (["Hello"], None, None)


def test_a_different_song_with_the_same_name_is_not_used(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.lyrics["Lemon"] = found(entry("Lemon", "Someone", "Wrong", duration=300))

    body = get_lyrics(client, site.publish(title="Singer - Lemon", duration=200)).json()

    assert (body["source"], body["lines"]) == (None, [])


def test_a_song_that_several_artists_recorded_is_used(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.lyrics["Lemon"] = found(
        *(entry("Lemon", artist, "Same line", duration=300) for artist in ("A1", "B1", "C1"))
    )

    body = get_lyrics(client, site.publish(title="Singer - Lemon", duration=200)).json()

    assert body["lines"] == ["Same line"]


def test_english_captions_give_the_meaning(client: TestClient, site: VideoSite, audd: Audd) -> None:
    audd.lyrics["Singer Song"] = found(entry("Song", "Singer", "보고 싶다"))
    captions = caption(audd, "en", "♪ I miss you ♪", "[Music]")

    body = get_lyrics(client, site.publish(title="Singer - Song", subtitles=captions)).json()

    assert body["meaning"] == ["I miss you"]


@pytest.mark.parametrize(
    ("title", "lines"), [("สามสิบ", ["สามสิบ"]), ("මැණිකේ", []), ("Chuttak Aye", [])]
)
def test_automatic_captions_must_be_in_the_language_of_the_title(
    client: TestClient, site: VideoSite, audd: Audd, title: str, lines: list[str]
) -> None:
    captions = caption(audd, "th-orig", "สามสิบ")

    body = get_lyrics(client, site.publish(title=title, automatic_captions=captions)).json()

    assert body["lines"] == lines
    assert body["source"] == ("automatic_captions" if lines else None)


def test_busy_lyrics_service_is_not_reported_as_no_lyrics(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.lyrics["Song"] = httpx.Response(429)

    response = get_lyrics(client, site.publish(title="Song"))

    assert (response.status_code, response.json()["error"]["code"]) == (502, "lyrics_failed")


def test_lyrics_of_a_known_song(client: TestClient, audd: Audd) -> None:
    audd.lyrics["Singer Song"] = found(entry("Song", "Singer", "Hello"))

    response = client.post("/api/lyrics", json={"title": "Song", "artist": "Singer"})

    assert response.json()["lines"] == ["Hello"]


def test_lyrics_need_a_video_or_a_song(client: TestClient) -> None:
    assert client.post("/api/lyrics", json={}).status_code == 400
