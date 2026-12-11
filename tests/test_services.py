"""Tests of the requests to the recognition services and the reading of their answers."""

import base64
import hashlib
import hmac
import io
import wave
from types import TracebackType
from typing import Any, Self

import aiohttp
import numpy as np
import pytest
from music_assistant_models.errors import (
    LoginFailed,
    RateLimited,
    ResourceTemporarilyUnavailable,
)

from song_recognition.constants import QUOTA_COOLDOWN_SECONDS, SAMPLE_SECONDS
from song_recognition.services import (
    AcrCloudService,
    AudDService,
    Recognition,
    ShazamService,
    normalize_host,
    parse_acrcloud_answer,
    parse_audd_answer,
    parse_shazam_answer,
)

SHAZAM_ANSWER: dict[str, Any] = {
    "matches": [{"id": "1", "offset": 42.5, "timeskew": 0.0, "frequencyskew": 0.0}],
    "track": {
        "key": "123",
        "title": "So What",
        "subtitle": "Miles Davis",
        "images": {"coverart": "https://img/small.jpg", "coverarthq": "https://img/hq.jpg"},
        "sections": [
            {
                "type": "SONG",
                "metadata": [
                    {"title": "Album", "text": "Kind of Blue"},
                    {"title": "Released", "text": "1959"},
                ],
            },
            {"type": "LYRICS"},
        ],
    },
}

ACRCLOUD_ANSWER: dict[str, Any] = {
    "status": {"code": 0, "msg": "Success", "version": "1.0"},
    "metadata": {
        "music": [
            {
                "acrid": "abc",
                "title": "Hello",
                "artists": [{"name": "Adele"}, {"name": "Guest"}],
                "album": {"name": "25"},
                "duration_ms": 295000,
                "play_offset_ms": 61000,
                "score": 100,
            }
        ]
    },
}

# as AudD answers when asked to look the song up on Apple Music and Spotify, shortened
AUDD_ANSWER: dict[str, Any] = {
    "status": "success",
    "result": {
        "artist": "Tears For Fears",
        "title": "Everybody Wants To Rule The World",
        "album": "Songs From The Big Chair",
        "release_date": "2014-11-10",
        "label": "UMC (Universal Music Catalogue)",
        "timecode": "00:56",
        "song_link": "https://lis.tn/NbkVb",
        "apple_music": {
            "artwork": {"width": 1500, "height": 1500, "url": "https://img/apple/{w}x{h}bb.jpg"},
            "durationInMillis": 261013,
        },
        "spotify": {
            "album": {
                "images": [
                    {"height": 640, "width": 640, "url": "https://img/spotify/640.jpg"},
                    {"height": 300, "width": 300, "url": "https://img/spotify/300.jpg"},
                ]
            },
            "duration_ms": 261022,
        },
    },
}


class _FakeResponse:
    """A response of the fake HTTP session."""

    def __init__(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
        self.status = status
        self.headers = headers or {}
        self._body = body

    async def __aenter__(self) -> Self:
        if isinstance(self._body, Exception):
            raise self._body
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    async def json(self, content_type: str | None = None) -> Any:
        if isinstance(self._body, str):
            # as aiohttp does: its JSON errors are ValueErrors
            raise ValueError(self._body)  # noqa: TRY004
        return self._body


class _FakeSession:
    """An HTTP session that records the requests and answers with a given response."""

    def __init__(self, response: _FakeResponse) -> None:
        self.response = response
        self.requests: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.requests.append((url, kwargs))
        return self.response


def _session(response: _FakeResponse) -> Any:
    return _FakeSession(response)


def _tone_wav(seconds: int = SAMPLE_SECONDS) -> bytes:
    """Return a mono 16 kHz WAV of a chord, enough for a fingerprint."""
    t = np.arange(16000 * seconds) / 16000
    chord = np.sum([np.sin(2 * np.pi * f * t) for f in (220, 277, 330, 440, 880)], axis=0) / 6
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes((chord * 32767).astype("<i2").tobytes())
    return buffer.getvalue()


def test_parse_shazam_match() -> None:
    """A Shazam match gives title, artist, album, the HQ cover and where the sample ends."""
    assert parse_shazam_answer(SHAZAM_ANSWER) == Recognition(
        title="So What",
        artist="Miles Davis",
        album="Kind of Blue",
        image_url="https://img/hq.jpg",
        position=42.5 + SAMPLE_SECONDS,
        identity="shazam:123",
    )


@pytest.mark.parametrize(
    "answer",
    [
        {"matches": [], "tagid": "x"},
        {"matches": [{"offset": 1}]},
        {"matches": [], "track": SHAZAM_ANSWER["track"]},
        {"matches": [{"offset": 1}], "track": {"key": "1"}},
        {"matches": {"offset": 1}, "track": SHAZAM_ANSWER["track"]},
    ],
)
def test_parse_shazam_no_match(answer: dict[str, Any]) -> None:
    """An answer without both a match and a titled track is no match."""
    assert parse_shazam_answer(answer) is None


def test_parse_shazam_minimal_track() -> None:
    """A match with only a title still names the song, keyed by artist and title."""
    recognition = parse_shazam_answer({"matches": [{}], "track": {"title": "Untitled"}})
    assert recognition == Recognition(title="Untitled")
    assert recognition.key == "\nuntitled"


def test_parse_acrcloud_match() -> None:
    """An ACRCloud match gives all artists, the album, its length and position."""
    recognition = parse_acrcloud_answer(ACRCLOUD_ANSWER)
    assert recognition == Recognition(
        title="Hello",
        artist="Adele, Guest",
        album="25",
        position=61.0,
        duration=295.0,
        identity="acrcloud:abc",
    )
    assert recognition.remaining == 234.0


def test_parse_acrcloud_no_result() -> None:
    """Code 1001 is no match, as is a success without music, or with music that isn't a list."""
    assert parse_acrcloud_answer({"status": {"code": 1001, "msg": "No result"}}) is None
    assert parse_acrcloud_answer({"status": {"code": 0}, "metadata": {"music": []}}) is None
    assert parse_acrcloud_answer({"status": {"code": 0}, "metadata": "none"}) is None
    assert parse_acrcloud_answer({"status": {"code": 0}, "metadata": {"music": {}}}) is None


@pytest.mark.parametrize("answer", [{}, {"status": "error"}, {"status": None}])
def test_parse_acrcloud_without_status(answer: dict[str, Any]) -> None:
    """An answer without a status object is a failed request, to be tried again later."""
    with pytest.raises(ResourceTemporarilyUnavailable):
        parse_acrcloud_answer(answer)


@pytest.mark.parametrize(
    ("code", "error"),
    [
        (3001, LoginFailed),
        (3014, LoginFailed),
        (3003, RateLimited),
        (3015, RateLimited),
        (2004, ResourceTemporarilyUnavailable),
        (None, ResourceTemporarilyUnavailable),
    ],
)
def test_parse_acrcloud_errors(code: int | None, error: type[Exception]) -> None:
    """Refused credentials, limits and other errors each raise what the provider acts on."""
    with pytest.raises(error):
        parse_acrcloud_answer({"status": {"code": code, "msg": "x"}})


def test_acrcloud_quota_waits_an_hour() -> None:
    """A project over its quota is not asked again for an hour."""
    with pytest.raises(RateLimited) as caught:
        parse_acrcloud_answer({"status": {"code": 3003, "msg": "limit"}})
    assert caught.value.backoff_time == QUOTA_COOLDOWN_SECONDS


def test_parse_audd_match() -> None:
    """An AudD match gives the song, Apple Music's cover and length, and where the sample ends."""
    recognition = parse_audd_answer(AUDD_ANSWER)
    assert recognition == Recognition(
        title="Everybody Wants To Rule The World",
        artist="Tears For Fears",
        album="Songs From The Big Chair",
        image_url="https://img/apple/1000x1000bb.jpg",
        position=56.0 + SAMPLE_SECONDS,
        duration=261.013,
        identity="audd:https://lis.tn/NbkVb",
    )
    assert recognition.remaining == pytest.approx(195.013)


def test_parse_audd_cover_and_length_from_spotify() -> None:
    """A song that is not on Apple Music gets its cover and length from Spotify."""
    song = {key: value for key, value in AUDD_ANSWER["result"].items() if key != "apple_music"}
    recognition = parse_audd_answer({"status": "success", "result": song})
    assert recognition is not None
    assert recognition.image_url == "https://img/spotify/640.jpg"
    assert recognition.duration == 261.022


def test_parse_audd_small_cover_keeps_its_size() -> None:
    """A cover smaller than the size asked for is taken at its own size."""
    artwork = {"width": 600, "height": 500, "url": "https://img/apple/{w}x{h}bb.jpg"}
    song = {"title": "Song", "apple_music": {"artwork": artwork}}
    recognition = parse_audd_answer({"status": "success", "result": song})
    assert recognition is not None
    assert recognition.image_url == "https://img/apple/500x500bb.jpg"


def test_parse_audd_song_on_neither() -> None:
    """A song on neither has no cover or length; without a link it is keyed by artist and title."""
    answer = {"status": "success", "result": {"title": "Untitled", "apple_music": None}}
    recognition = parse_audd_answer(answer)
    assert recognition == Recognition(title="Untitled")
    assert recognition.key == "\nuntitled"


@pytest.mark.parametrize(
    ("timecode", "seconds"),
    [
        ("00:56", 56),
        ("02:32", 152),
        ("01:02:03", 3723),
        ("", None),
        ("soon", None),
        ("-1:30", None),
        ("1:2:3:4", None),
        (None, None),
        (56, None),
    ],
)
def test_parse_audd_timecode(timecode: Any, seconds: int | None) -> None:
    """The timecode, minutes and seconds with hours when needed, is where the sample starts."""
    answer = {"status": "success", "result": {"title": "Song", "timecode": timecode}}
    recognition = parse_audd_answer(answer)
    assert recognition is not None
    assert recognition.position == (None if seconds is None else seconds + SAMPLE_SECONDS)


@pytest.mark.parametrize(
    "answer",
    [
        {"status": "success", "result": None},
        {"status": "success"},
        {"status": "success", "result": []},
        {"status": "success", "result": {"artist": "Somebody"}},
    ],
)
def test_parse_audd_no_match(answer: dict[str, Any]) -> None:
    """A success without a titled result is no match."""
    assert parse_audd_answer(answer) is None


@pytest.mark.parametrize("answer", [{}, {"status": None}, {"result": AUDD_ANSWER["result"]}])
def test_parse_audd_without_status(answer: dict[str, Any]) -> None:
    """An answer that says neither success nor error is a failed request, to be tried again later."""
    with pytest.raises(ResourceTemporarilyUnavailable):
        parse_audd_answer(answer)


@pytest.mark.parametrize(
    ("code", "error"),
    [
        (900, LoginFailed),
        (901, LoginFailed),
        (903, LoginFailed),
        (902, RateLimited),
        (300, ResourceTemporarilyUnavailable),
        (None, ResourceTemporarilyUnavailable),
    ],
)
def test_parse_audd_errors(code: int | None, error: type[Exception]) -> None:
    """A refused token, a used-up account and other errors each raise what the provider acts on."""
    with pytest.raises(error):
        parse_audd_answer({"status": "error", "error": {"error_code": code, "error_message": "x"}})


def test_parse_audd_error_without_details() -> None:
    """An error that says nothing more is a failed request, to be tried again later."""
    with pytest.raises(ResourceTemporarilyUnavailable):
        parse_audd_answer({"status": "error"})


def test_parse_audd_error_with_a_result_is_not_a_song() -> None:
    """An error is never read as a match, even when a result comes with it."""
    answer = {
        "status": "error",
        "error": {"error_code": 903, "error_message": "disabled"},
        "result": {"artist": "A notice", "title": "Not a song"},
    }
    with pytest.raises(LoginFailed):
        parse_audd_answer(answer)


def test_audd_limit_waits_an_hour() -> None:
    """An account with no requests left is not asked again for an hour."""
    with pytest.raises(RateLimited) as caught:
        parse_audd_answer({"status": "error", "error": {"error_code": 902, "error_message": "x"}})
    assert caught.value.backoff_time == QUOTA_COOLDOWN_SECONDS


@pytest.mark.parametrize(
    "host",
    [
        "identify-eu-west-1.acrcloud.com",
        " https://identify-eu-west-1.acrcloud.com/ ",
        "http://identify-eu-west-1.acrcloud.com/v1/identify",
    ],
)
def test_normalize_host(host: str) -> None:
    """The host may be entered as a URL; only the host is kept."""
    assert normalize_host(host) == "identify-eu-west-1.acrcloud.com"


def test_acrcloud_signature() -> None:
    """The signature is the base64 HMAC-SHA1 of the documented string, keyed by the secret."""
    service = AcrCloudService(_session(_FakeResponse(200, {})), "h", "KEY", "SECRET")
    expected = base64.b64encode(
        hmac.new(b"SECRET", b"POST\n/v1/identify\nKEY\naudio\n1\n1700000000", hashlib.sha1).digest()
    ).decode()
    assert service.sign("1700000000") == expected


async def test_acrcloud_request() -> None:
    """The sample goes to the project's host as a signed multipart form."""
    session = _FakeSession(_FakeResponse(200, ACRCLOUD_ANSWER))
    service = AcrCloudService(session, "https://host.example/", "KEY", "SECRET")  # type: ignore[arg-type]
    recognition = await service.recognize(b"RIFFdata")
    assert recognition is not None
    assert recognition.title == "Hello"
    url, kwargs = session.requests[0]
    assert url == "https://host.example/v1/identify"
    form = kwargs["data"]
    assert isinstance(form, aiohttp.FormData)
    fields = {field[0]["name"]: field[2] for field in form._fields}
    assert fields["access_key"] == "KEY"
    assert fields["data_type"] == "audio"
    assert fields["signature_version"] == "1"
    assert fields["sample_bytes"] == str(len(b"RIFFdata"))
    assert fields["sample"] == b"RIFFdata"
    assert fields["signature"] == service.sign(fields["timestamp"])


async def test_audd_request() -> None:
    """The sample goes to AudD as a multipart form, with the token and where to look the song up."""
    session = _FakeSession(_FakeResponse(200, AUDD_ANSWER))
    service = AudDService(session, "TOKEN")  # type: ignore[arg-type]
    recognition = await service.recognize(b"RIFFdata")
    assert recognition is not None
    assert recognition.title == "Everybody Wants To Rule The World"
    url, kwargs = session.requests[0]
    assert url == "https://api.audd.io/"
    form = kwargs["data"]
    assert isinstance(form, aiohttp.FormData)
    fields = {field[0]["name"]: field[2] for field in form._fields}
    assert fields == {"api_token": "TOKEN", "return": "apple_music,spotify", "file": b"RIFFdata"}


async def test_shazam_request() -> None:
    """A fingerprint of the sample goes to Shazam as its app sends it."""
    session = _FakeSession(_FakeResponse(200, SHAZAM_ANSWER))
    service = ShazamService(session)  # type: ignore[arg-type]
    recognition = await service.recognize(_tone_wav())
    assert recognition is not None
    assert recognition.title == "So What"
    url, kwargs = session.requests[0]
    assert url.startswith("https://amp.shazam.com/discovery/v5/en-US/US/iphone/-/tag/")
    assert kwargs["headers"]["User-Agent"].startswith("Dalvik/")
    body = kwargs["json"]
    assert body["signature"]["uri"].startswith("data:audio/vnd.shazam.sig;base64,")
    assert body["signature"]["samplems"] > 0


async def test_shazam_unreadable_sample() -> None:
    """A sample the fingerprinter cannot read fails the attempt without a request."""
    session = _FakeSession(_FakeResponse(200, SHAZAM_ANSWER))
    service = ShazamService(session)  # type: ignore[arg-type]
    with pytest.raises(ResourceTemporarilyUnavailable):
        await service.recognize(b"not a wav file")
    assert session.requests == []


async def test_http_429_is_a_rate_limit_with_its_wait() -> None:
    """HTTP 429 raises a rate limit with the wait the service asked for."""
    session = _FakeSession(_FakeResponse(429, {}, {"Retry-After": "120"}))
    service = AcrCloudService(session, "h", "k", "s")  # type: ignore[arg-type]
    with pytest.raises(RateLimited) as caught:
        await service.recognize(b"RIFF")
    assert caught.value.backoff_time == 120


@pytest.mark.parametrize(
    "response",
    [
        _FakeResponse(500, {}),
        _FakeResponse(200, "<html>"),
        _FakeResponse(200, ["a list"]),
        _FakeResponse(200, aiohttp.ClientConnectionError("down")),
        _FakeResponse(200, TimeoutError()),
    ],
)
async def test_request_failures_are_temporary(response: _FakeResponse) -> None:
    """Server errors, answers that are no JSON object and network errors may be retried."""
    service = AcrCloudService(_session(response), "h", "k", "s")
    with pytest.raises(ResourceTemporarilyUnavailable):
        await service.recognize(b"RIFF")
