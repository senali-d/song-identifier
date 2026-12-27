import array
from email import message_from_bytes
from itertools import pairwise
from pathlib import Path
from typing import Any

import httpx
import httpx2
import pytest
from conftest import Audd, VideoSite, run_ffmpeg
from fastapi.testclient import TestClient
from yt_dlp.utils import ExtractorError, GeoRestrictedError

SONG = {
    "artist": "Imagine Dragons",
    "title": "Warriors",
    "album": "Warriors",
    "release_date": "2014-09-18",
    "label": "Universal Music",
    "timecode": "02:32",
    "song_link": "https://lis.tn/Warriors",
}
WARRIORS = {
    "title": "Warriors",
    "artist": "Imagine Dragons",
    "album": "Warriors",
    "release_date": "2014-09-18",
    "link": "https://lis.tn/Warriors",
}
PARODY = {
    "artist": "Emo Headache",
    "title": "Rick Roll Execution",
    "album": "Songs In The Key Of Sheitan",
    "song_link": "https://lis.tn/RickRollExecution",
}
COMPILATION = {"artist": "Various Artists", "title": "Warriors", "song_link": "https://lis.tn/"}
# What AudD really returned for a clip of "Never Gonna Give You Up".
DJ_MIX = {
    "artist": "Nico Vallorani DJ",
    "title": "80's 90's Mix",
    "album": "80's 90's Mix",
    "timecode": "01:55",
    "song_link": "https://lis.tn/",
}
WARRIORS_WITHOUT_ARTIST = {
    "title": "Warriors",
    "artist": None,
    "album": None,
    "release_date": None,
    "link": None,
}

THIRTY = "สามสิบยังแจ๋ว"
THIRTY_SUGGESTION = {
    "title": THIRTY,
    "artist": "Yodruk Salakjai",
    "link": "https://www.youtube.com/watch?v=id0",
}


def identify(client: TestClient, url: str, heard: str = "") -> httpx2.Response:
    return client.post("/api/identify", json={"url": url, "heard": heard})


def assert_error(response: httpx2.Response, status: int, code: str) -> None:
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert response.json()["error"]["message"]


def received_fields(request: httpx.Request) -> dict[str, bytes]:
    """Decode the multipart form that AudD received."""
    header = f"Content-Type: {request.headers['content-type']}\r\n\r\n".encode()
    parts: Any = message_from_bytes(header + request.content).get_payload()
    return {
        part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
        for part in parts
    }


def listen(mp3: bytes) -> tuple[float, float]:
    """Return a clip's length in seconds and the frequency of its tone."""
    pcm = array.array("h", run_ffmpeg("-i", "-", "-f", "s16le", "-ar", "8000", "-", stdin=mp3))
    seconds = len(pcm) / 8000
    crossings = sum((a < 0) != (b < 0) for a, b in pairwise(pcm))
    return seconds, crossings / 2 / seconds


def test_names_the_song(client: TestClient, site: VideoSite, audd: Audd) -> None:
    audd.will_find(SONG)

    title = "Imagine Dragons - WARRIORS (Official Video)"
    response = identify(client, site.publish(duration=60, title=title))

    assert response.status_code == 200
    assert response.json() == {
        "song": WARRIORS,
        "confirmed": True,
        "suggestions": [],
        "video_title": title,
    }
    assert len(site.media_requests) == 1
    assert len(audd.requests) == 1


def test_token_reaches_audd_only(client: TestClient, site: VideoSite, audd: Audd) -> None:
    audd.will_fail(900, "Wrong api_token secret-token")

    response = identify(client, site.publish())

    assert received_fields(audd.requests[0])["api_token"] == b"secret-token"
    assert "secret-token" not in response.text


def test_tries_the_next_sample_after_no_match(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.will_find(None, SONG)

    response = identify(client, site.publish(title="Warriors"))

    assert response.json()["song"] == WARRIORS
    assert len(audd.requests) == 2


def test_prefers_a_later_match_that_names_the_artist(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.will_find(COMPILATION, SONG)

    assert identify(client, site.publish()).json()["song"] == WARRIORS


def test_does_not_settle_for_a_mix_or_parody(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.will_find(DJ_MIX, PARODY, SONG)

    response = identify(client, site.publish(title="Imagine Dragons - Warriors (4K Remaster)"))

    assert response.json()["song"] == WARRIORS
    assert response.json()["confirmed"] is True


def test_two_samples_confirm_a_song(client: TestClient, site: VideoSite, audd: Audd) -> None:
    audd.will_find(PARODY, SONG, SONG | {"title": "Warriors (2022 Remaster)"})

    response = identify(client, site.publish())

    assert response.json()["song"] == WARRIORS
    assert response.json()["confirmed"] is True


@pytest.mark.parametrize("video_title", ["Holiday video", "Warriorship explained"])
def test_a_lone_match_is_not_confirmed(
    client: TestClient, site: VideoSite, audd: Audd, video_title: str
) -> None:
    audd.will_find(None, SONG, None)

    response = identify(client, site.publish(title=video_title))

    assert response.json()["song"] == WARRIORS
    assert response.json()["confirmed"] is False


def test_trusts_the_match_that_agrees_with_the_video_title(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.will_find(DJ_MIX, COMPILATION, DJ_MIX)

    response = identify(client, site.publish(title="Imagine Dragons - WARRIORS (Official Video)"))

    assert response.json()["song"] == WARRIORS_WITHOUT_ARTIST


def test_returns_the_title_when_no_match_names_the_artist(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.will_find(None, COMPILATION, COMPILATION)

    response = identify(client, site.publish())

    assert response.status_code == 200
    assert response.json()["song"] == WARRIORS_WITHOUT_ARTIST


def test_keeps_the_title_when_audd_fails_after_a_match(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.will_find(COMPILATION)
    audd.will_fail(901)

    assert identify(client, site.publish()).json()["song"] == WARRIORS_WITHOUT_ARTIST


def test_no_match(client: TestClient, site: VideoSite, audd: Audd) -> None:
    audd.will_find(None, None)
    audd.will_fail(300, "Fingerprinting error")

    assert_error(identify(client, site.publish()), 404, "no_match")
    assert len(audd.requests) == 3


def test_words_heard_find_a_song_that_the_sound_does_not(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.will_find(None, None, None)
    site.search_results["songs: สามสิบทำไมยังสวย"] = [THIRTY, "Other", THIRTY, THIRTY, "30"]

    body = identify(client, site.publish(), heard="  สามสิบทำไมยังสวย ").json()

    assert body["song"] is None
    assert body["suggestions"] == [THIRTY_SUGGESTION | {"source": "heard"}]


def test_caption_finds_the_song_when_the_words_do_not(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.will_find(None, None, None)
    site.search_results["songs: sam sip siyen suwai"] = ["Marjaani", "Sugar", "Thik Thak"]
    site.search_results["videos: sam sip siyen suwai"] = ["Unrelated"]
    site.search_results["songs: สามสิบยังแจ๋วจริงๆ"] = [THIRTY] * 5
    title = "W. - สามสิบยังแจ๋วจริงๆ 🤭  LETS PARTY #QueenBint33rdBDay #1"

    url = site.publish(title=title, uploader="W.")
    body = identify(client, url, heard="sam sip siyen suwai").json()

    assert body["suggestions"] == [THIRTY_SUGGESTION | {"source": "caption"}]


def test_sound_match_that_agrees_with_the_words_is_confirmed(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.will_find(SONG)
    site.search_results["songs: here we are"] = ["Warriors"] * 3

    body = identify(client, site.publish(), heard="here we are").json()

    assert (body["song"], body["confirmed"]) == (WARRIORS, True)
    assert len(audd.requests) == 1


def test_words_still_work_when_audd_is_out_of_requests(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.will_fail(901)
    site.search_results["songs: thirty"] = [THIRTY] * 3

    response = identify(client, site.publish(), heard="thirty")

    assert response.status_code == 200
    assert response.json()["suggestions"] == [THIRTY_SUGGESTION | {"source": "heard"}]


def test_misheard_words_fall_back_to_videos(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.will_find(None, None, None)
    site.search_results["songs: and dessert you"] = ["Dessert", "Runnin", "Rivers"]
    site.search_results["videos: and dessert you"] = ["Never Gonna Give You Up (Lyrics)"]

    body = identify(client, site.publish(), heard="and dessert you").json()

    assert [(s["title"], s["source"]) for s in body["suggestions"]] == [
        ("Never Gonna Give You Up (Lyrics)", "video_search")
    ]


@pytest.mark.parametrize("code", [900, 901, 902])
def test_audd_token_or_quota_error(
    client: TestClient, site: VideoSite, audd: Audd, code: int
) -> None:
    audd.will_fail(code)

    assert_error(identify(client, site.publish()), 503, "provider_limit")
    assert len(audd.requests) == 1


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, json={"status": "error", "error": {"error_code": 1000}}),
        httpx.Response(200, json={"status": "success"}),
        httpx.Response(502, text="<html>Bad gateway</html>"),
        httpx.ConnectTimeout("timed out"),
    ],
    ids=["server error", "no result", "not JSON", "timeout"],
)
def test_audd_problem(
    client: TestClient, site: VideoSite, audd: Audd, reply: httpx.Response | Exception
) -> None:
    audd.replies.append(reply)

    assert_error(identify(client, site.publish()), 502, "provider_error")


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not a url",
        "ftp://videos.example/page0",
        "file:///etc/passwd",
        "https://videos.example/page0#__youtubedl_smuggle=%7B%7D",
    ],
)
def test_invalid_url(client: TestClient, url: str) -> None:
    assert_error(identify(client, url), 400, "invalid_url")


@pytest.mark.parametrize("body", [{}, {"url": None, "heard": "  "}])
def test_nothing_to_search(client: TestClient, body: dict[str, Any]) -> None:
    assert_error(client.post("/api/identify", json=body), 400, "nothing_to_search")


def test_words_work_without_a_link(client: TestClient, site: VideoSite, audd: Audd) -> None:
    site.search_results["songs: thirty"] = [THIRTY] * 3
    site.search_results["videos: misheard"] = ["A video"]

    song = client.post("/api/identify", json={"url": None, "heard": "thirty"}).json()
    video = client.post("/api/identify", json={"url": None, "heard": "misheard"}).json()

    assert song["suggestions"] == [THIRTY_SUGGESTION | {"source": "heard"}]
    assert (song["song"], song["video_title"]) == (None, None)
    assert [s["title"] for s in video["suggestions"]] == ["A video"]
    assert audd.requests == []


@pytest.mark.parametrize(
    ("typed", "thai"),
    [
        ("sam sip siyen suwai", "สาม สิบ สวย"),
        ("sam sip tammai yang suay", "สาม สิบ ทำไม ยัง สวย"),
        ("mai rak ter ja rak krai", "ไม่ รัก เธอ จะ รัก ใคร"),
    ],
)
@pytest.mark.parametrize("first_results", [[], ["เพลงอื่น", "Other", "Another"]])
def test_thai_typed_by_ear_is_searched_in_thai(
    client: TestClient, site: VideoSite, typed: str, thai: str, first_results: list[str]
) -> None:
    site.search_results[f"videos: {typed}"] = first_results
    site.search_results[f"videos: {thai} เพลง"] = ["Found in Thai"]

    body = client.post("/api/identify", json={"heard": typed}).json()

    assert [s["title"] for s in body["suggestions"]] == ["Found in Thai", *first_results]


def test_other_languages_are_not_searched_in_thai(client: TestClient, site: VideoSite) -> None:
    site.search_results["videos: sam sip"] = ["Song", "Lied", "Cancion"]
    site.search_results["videos: สาม สิบ เพลง"] = ["Found in Thai"]

    body = client.post("/api/identify", json={"heard": "sam sip"}).json()

    assert [s["title"] for s in body["suggestions"]] == ["Song", "Lied", "Cancion"]


def test_words_that_find_nothing(client: TestClient) -> None:
    response = client.post("/api/identify", json={"url": None, "heard": "zzz"})

    assert_error(response, 404, "words_not_found")


@pytest.mark.parametrize(
    "url", ["https://blog.example/post", "https://open.spotify.com/track/1lgN0A2Vki2FTON5PYq42m"]
)
def test_unsupported_site(client: TestClient, url: str) -> None:
    assert_error(identify(client, url), 400, "unsupported_site")


def test_never_contacts_a_private_host(client: TestClient, site: VideoSite) -> None:
    # yt-dlp's Mediasite extractor accepts this path on any host.
    path = "/Mediasite/Play/2db6c271681e4f199af3c60d1f82869b1d"

    assert_error(identify(client, site.media_url + path), 400, "unsupported_site")
    assert_error(identify(client, f"http://wiki.internal{path}"), 400, "unsupported_site")
    assert site.media_requests == []


@pytest.mark.parametrize(
    ("metadata", "code"),
    [({"duration": 3601}, "too_long"), ({"is_live": True}, "live_stream")],
)
def test_rejects_before_downloading(
    client: TestClient, site: VideoSite, audd: Audd, metadata: dict[str, Any], code: str
) -> None:
    assert_error(identify(client, site.publish(**metadata)), 422, code)
    assert site.media_requests == []
    assert audd.requests == []


def test_rejects_a_playlist(client: TestClient, site: VideoSite) -> None:
    videos = [{"_type": "url", "url": site.publish()} for _ in range(2)]
    playlist = site.publish_page({"_type": "playlist", "title": "Mix", "entries": videos})

    assert_error(identify(client, playlist), 422, "not_single_video")
    assert site.media_requests == []


@pytest.mark.parametrize(
    "error", [ExtractorError("Private video", expected=True), GeoRestrictedError("Not here")]
)
def test_unavailable_video(client: TestClient, site: VideoSite, error: Exception) -> None:
    assert_error(identify(client, site.publish_page(error)), 422, "video_unavailable")


def test_failed_download(client: TestClient, site: VideoSite, audd: Audd) -> None:
    assert_error(identify(client, site.publish_file("missing.mp3")), 502, "download_failed")
    assert audd.requests == []


def test_file_over_the_size_limit(client: TestClient, site: VideoSite, audd: Audd) -> None:
    with (site.media_root / "huge.mp3").open("wb") as huge:
        huge.truncate(301 * 1024 * 1024)

    assert_error(identify(client, site.publish_file("huge.mp3")), 422, "too_large")
    assert audd.requests == []


def test_video_without_sound(client: TestClient, site: VideoSite, audd: Audd) -> None:
    clip = site.media_root / "silent.mp4"
    run_ffmpeg("-f", "lavfi", "-i", "color=black:s=64x64:d=60", str(clip))

    assert_error(identify(client, site.publish_file("silent.mp4")), 422, "no_audio")
    assert audd.requests == []


def test_skips_the_silent_part_of_a_video(client: TestClient, site: VideoSite, audd: Audd) -> None:
    audd.will_find(None)
    picture = ["-f", "lavfi", "-i", "color=black:s=64x64:d=60"]
    sound = ["-f", "lavfi", "-i", "sine=duration=20"]
    run_ffmpeg(*picture, *sound, str(site.media_root / "sound_ends_early.mp4"))

    assert_error(identify(client, site.publish_file("sound_ends_early.mp4")), 404, "no_match")
    assert len(audd.requests) == 1


def test_samples_come_from_across_the_video(
    client: TestClient, site: VideoSite, audd: Audd
) -> None:
    audd.will_find(None, None, None)

    # The pitch rises by 100 Hz every 12 seconds: 400, 500, 600, 700, 800.
    identify(client, site.publish(seconds=60, frequency="400+100*floor(t/12)"))

    heard = [listen(received_fields(request)["file"]) for request in audd.requests]
    assert [seconds for seconds, _ in heard] == pytest.approx([12, 12, 12], abs=0.1)
    assert [frequency for _, frequency in heard] == pytest.approx([500, 600, 700], abs=10)


@pytest.mark.parametrize(
    ("seconds", "sample_lengths"), [(5, [5]), (20, [12, 12]), (48, [12, 12, 12])]
)
def test_short_videos_get_fewer_samples(
    client: TestClient, site: VideoSite, audd: Audd, seconds: int, sample_lengths: list[int]
) -> None:
    audd.will_find(*[None for _ in sample_lengths])

    assert_error(identify(client, site.publish(seconds)), 404, "no_match")
    lengths = [listen(received_fields(request)["file"])[0] for request in audd.requests]
    assert lengths == pytest.approx(sample_lengths, abs=0.1)


def test_removes_the_downloaded_files(
    client: TestClient,
    site: VideoSite,
    audd: Audd,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(downloads))
    audd.will_find(SONG)
    audd.will_fail(901)

    assert identify(client, site.publish(title="Warriors")).status_code == 200
    assert identify(client, site.publish()).status_code == 503
    assert list(downloads.iterdir()) == []


def test_serves_the_page(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
