"""The recognition services: each one turns a short audio sample into the song it holds."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import aiohttp
from music_assistant_models.errors import (
    LoginFailed,
    RateLimited,
    ResourceTemporarilyUnavailable,
)

from music_assistant.helpers.throttle_retry import parse_retry_after

from .constants import (
    QUOTA_COOLDOWN_SECONDS,
    RATE_LIMIT_COOLDOWN_SECONDS,
    REQUEST_TIMEOUT_SECONDS,
    SAMPLE_SECONDS,
)

if TYPE_CHECKING:
    from shazamio_core import Recognizer

SHAZAM_URL = (
    "https://amp.shazam.com/discovery/v5/{language}/{country}/iphone/-/tag/{uuid_1}/{uuid_2}"
)
SHAZAM_QUERY = {
    "sync": "true",
    "webv3": "true",
    "sampling": "true",
    "connected": "",
    "shazamapiversion": "v3",
    "sharehub": "true",
    "hubv5minorversion": "v5.1",
    "hidelb": "true",
    "video": "v3",
}
SHAZAM_LANGUAGE = "en-US"
SHAZAM_COUNTRY = "US"
# Shazam's API answers app clients only; a browser user agent gets the website instead
SHAZAM_HEADERS = {
    "X-Shazam-Platform": "IPHONE",
    "X-Shazam-AppVersion": "14.1.0",
    "Accept": "*/*",
    "Accept-Language": SHAZAM_LANGUAGE,
    "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 5.0.2; VS980 4G Build/LRX22G)",
}

ACRCLOUD_PATH = "/v1/identify"
ACRCLOUD_NO_RESULT = 1001
ACRCLOUD_BAD_CREDENTIALS = frozenset({3001, 3014})
ACRCLOUD_QUOTA_EXCEEDED = 3003
ACRCLOUD_QPS_EXCEEDED = 3015


@dataclass(frozen=True)
class Recognition:
    """A song a service recognised in a sample."""

    title: str
    artist: str | None = None
    album: str | None = None
    image_url: str | None = None
    # seconds into the song where the sample ends, and the song's length, when known
    position: float | None = None
    duration: float | None = None
    # what identifies the recording at the service, to tell a new song from the same one
    identity: str | None = None

    @property
    def key(self) -> str:
        """Return what tells this song apart from another one."""
        if self.identity:
            return self.identity
        return f"{self.artist or ''}\n{self.title}".casefold()

    @property
    def remaining(self) -> float | None:
        """Return the seconds of the song still to play after the sample, when known."""
        if self.position is None or self.duration is None:
            return None
        return max(0.0, self.duration - self.position)


class RecognitionService(ABC):
    """A service that recognises songs in audio samples."""

    name: str

    def __init__(self, http_session: aiohttp.ClientSession) -> None:
        """
        Initialize the service.

        :param http_session: The HTTP session of the server, for the requests to the service.
        """
        self._http_session = http_session

    @abstractmethod
    async def recognize(self, wav: bytes) -> Recognition | None:
        """
        Return the song in a sample, None when the service found none.

        :param wav: The sample: a mono 16-bit WAV file.
        :raises RateLimited: When the service asks to wait; backoff_time says how long.
        :raises LoginFailed: When the service refuses the credentials.
        :raises ResourceTemporarilyUnavailable: When the request failed and may be retried later.
        """


class ShazamService(RecognitionService):
    """Shazam, through the API its own app uses."""

    name = "Shazam"

    def __init__(self, http_session: aiohttp.ClientSession) -> None:
        """
        Initialize the service.

        :param http_session: The HTTP session of the server, for the requests to the service.
        """
        super().__init__(http_session)
        self._recognizer: Recognizer | None = None

    async def recognize(self, wav: bytes) -> Recognition | None:
        """
        Return the song in a sample, None when Shazam found none.

        :param wav: The sample: a mono 16-bit WAV file.
        """
        from shazamio_core import Recognizer, SearchParams, SignatureError  # noqa: PLC0415

        if self._recognizer is None:
            self._recognizer = Recognizer(segment_duration_seconds=SAMPLE_SECONDS)
        try:
            # the fingerprint is computed by the Rust extension off the event loop
            signature = await self._recognizer.recognize_bytes(
                wav, SearchParams(segment_duration_seconds=SAMPLE_SECONDS)
            )
        except SignatureError as err:
            msg = f"could not fingerprint the sample: {err}"
            raise ResourceTemporarilyUnavailable(msg) from err
        body = {
            "timezone": signature.timezone,
            "signature": {
                "uri": signature.signature.uri,
                "samplems": signature.signature.samples,
            },
            "timestamp": signature.timestamp,
            "context": {},
            "geolocation": {},
        }
        url = SHAZAM_URL.format(
            language=SHAZAM_LANGUAGE,
            country=SHAZAM_COUNTRY,
            uuid_1=str(uuid.uuid4()).upper(),
            uuid_2=str(uuid.uuid4()).upper(),
        )
        answer = await _request_json(
            self._http_session.post(
                url,
                params=SHAZAM_QUERY,
                headers=SHAZAM_HEADERS,
                json=body,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS),
            )
        )
        return parse_shazam_answer(answer)


class AcrCloudService(RecognitionService):
    """ACRCloud's Identification API, with the user's own project."""

    name = "ACRCloud"

    def __init__(
        self,
        http_session: aiohttp.ClientSession,
        host: str,
        access_key: str,
        access_secret: str,
    ) -> None:
        """
        Initialize the service.

        :param http_session: The HTTP session of the server, for the requests to the service.
        :param host: The host of the user's ACRCloud project, such as
            identify-eu-west-1.acrcloud.com.
        :param access_key: The access key of the project.
        :param access_secret: The access secret of the project.
        """
        super().__init__(http_session)
        self._host = normalize_host(host)
        self._access_key = access_key
        self._access_secret = access_secret

    async def recognize(self, wav: bytes) -> Recognition | None:
        """
        Return the song in a sample, None when ACRCloud found none.

        :param wav: The sample: a mono 16-bit WAV file.
        """
        timestamp = str(int(time.time()))
        form = aiohttp.FormData()
        form.add_field("access_key", self._access_key)
        form.add_field("data_type", "audio")
        form.add_field("signature_version", "1")
        form.add_field("timestamp", timestamp)
        form.add_field("signature", self.sign(timestamp))
        form.add_field("sample_bytes", str(len(wav)))
        form.add_field("sample", wav, filename="sample.wav", content_type="audio/wav")
        answer = await _request_json(
            self._http_session.post(
                f"https://{self._host}{ACRCLOUD_PATH}",
                data=form,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS),
            )
        )
        return parse_acrcloud_answer(answer)

    def sign(self, timestamp: str) -> str:
        """
        Return the signature of a request made at the given time.

        :param timestamp: The timestamp sent with the request, in seconds since the epoch.
        """
        string_to_sign = f"POST\n{ACRCLOUD_PATH}\n{self._access_key}\naudio\n1\n{timestamp}"
        digest = hmac.new(
            self._access_secret.encode(), string_to_sign.encode(), hashlib.sha1
        ).digest()
        return base64.b64encode(digest).decode()


def normalize_host(host: str) -> str:
    """
    Return the host of an ACRCloud project as entered, without a scheme, path or spaces.

    :param host: The host as the user entered it, possibly a URL.
    """
    host = host.strip()
    for scheme in ("https://", "http://"):
        if host.lower().startswith(scheme):
            host = host[len(scheme) :]
    return host.split("/", 1)[0]


def parse_shazam_answer(answer: dict[str, Any]) -> Recognition | None:
    """
    Return the song in an answer of Shazam, None when it holds no match.

    :param answer: The JSON answer of Shazam's recognition endpoint.
    """
    track = answer.get("track")
    matches = answer.get("matches")
    if not isinstance(matches, list):
        matches = []
    if not isinstance(track, dict) or not matches or not track.get("title"):
        return None
    album: str | None = None
    for section in track.get("sections") or []:
        if not isinstance(section, dict) or section.get("type") != "SONG":
            continue
        for item in section.get("metadata") or []:
            if isinstance(item, dict) and item.get("title") == "Album" and item.get("text"):
                album = str(item["text"])
    images = track.get("images")
    if not isinstance(images, dict):
        images = {}
    image_url = images.get("coverarthq") or images.get("coverart") or None
    offset = matches[0].get("offset") if isinstance(matches[0], dict) else None
    return Recognition(
        title=str(track["title"]),
        artist=str(track["subtitle"]) if track.get("subtitle") else None,
        album=album,
        image_url=str(image_url) if image_url else None,
        # the offset is where the sample starts in the song
        position=float(offset) + SAMPLE_SECONDS if isinstance(offset, int | float) else None,
        identity=f"shazam:{track['key']}" if track.get("key") else None,
    )


def parse_acrcloud_answer(answer: dict[str, Any]) -> Recognition | None:
    """
    Return the song in an answer of ACRCloud, None when it holds no match.

    :param answer: The JSON answer of ACRCloud's Identification API.
    :raises LoginFailed: When ACRCloud refuses the credentials.
    :raises RateLimited: When the project is over its quota or its requests per second.
    :raises ResourceTemporarilyUnavailable: For any other error ACRCloud reports.
    """
    status = answer.get("status")
    if not isinstance(status, dict):
        msg = "ACRCloud answered without a status"
        raise ResourceTemporarilyUnavailable(msg)
    code = status.get("code")
    message = str(status.get("msg") or "unknown error")
    if code == ACRCLOUD_NO_RESULT:
        return None
    if code in ACRCLOUD_BAD_CREDENTIALS:
        msg = f"ACRCloud refused the access key or secret: {message}"
        raise LoginFailed(msg)
    if code == ACRCLOUD_QUOTA_EXCEEDED:
        msg = f"ACRCloud project is over its quota: {message}"
        raise RateLimited(msg, backoff_time=QUOTA_COOLDOWN_SECONDS)
    if code == ACRCLOUD_QPS_EXCEEDED:
        msg = f"ACRCloud asked to slow down: {message}"
        raise RateLimited(msg, backoff_time=RATE_LIMIT_COOLDOWN_SECONDS)
    if code != 0:
        msg = f"ACRCloud error {code}: {message}"
        raise ResourceTemporarilyUnavailable(msg)
    metadata = answer.get("metadata")
    music = metadata.get("music") if isinstance(metadata, dict) else None
    if not isinstance(music, list):
        music = []
    if not music or not isinstance(music[0], dict) or not music[0].get("title"):
        return None
    song = music[0]
    artists = [
        str(artist["name"])
        for artist in song.get("artists") or []
        if isinstance(artist, dict) and artist.get("name")
    ]
    album = song.get("album")
    if not isinstance(album, dict):
        album = {}
    offset_ms = song.get("play_offset_ms")
    duration_ms = song.get("duration_ms")
    return Recognition(
        title=str(song["title"]),
        artist=", ".join(artists) or None,
        album=str(album["name"]) if album.get("name") else None,
        position=offset_ms / 1000 if isinstance(offset_ms, int | float) else None,
        duration=duration_ms / 1000
        if isinstance(duration_ms, int | float) and duration_ms
        else None,
        identity=f"acrcloud:{song['acrid']}" if song.get("acrid") else None,
    )


async def _request_json(request: Any) -> dict[str, Any]:
    """
    Send a request and return its JSON answer.

    :param request: The request context of the HTTP session, not yet entered.
    :raises RateLimited: On HTTP 429, with the wait the service asked for.
    :raises ResourceTemporarilyUnavailable: When the request failed or the answer is no JSON.
    """
    try:
        async with request as response:
            if response.status == 429:
                wait = parse_retry_after(response.headers.get("Retry-After"))
                msg = "the service asked to slow down"
                raise RateLimited(msg, backoff_time=wait or RATE_LIMIT_COOLDOWN_SECONDS)
            if response.status >= 400:
                msg = f"the service answered HTTP {response.status}"
                raise ResourceTemporarilyUnavailable(msg)
            answer = await response.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        msg = f"request failed: {err or type(err).__name__}"
        raise ResourceTemporarilyUnavailable(msg) from err
    if not isinstance(answer, dict):
        msg = "the service answered something other than a JSON object"
        raise ResourceTemporarilyUnavailable(msg)
    return answer
