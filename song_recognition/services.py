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

AUDD_URL = "https://api.audd.io/"
# where AudD looks a recognised song up, for its length and cover art
AUDD_RETURN = "apple_music,spotify"
AUDD_BAD_TOKEN = frozenset({900, 901, 903})
AUDD_LIMIT_REACHED = 902
# the cover art is asked for at this many pixels, or its own size when smaller
AUDD_ARTWORK_PIXELS = 1000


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


class AudDService(RecognitionService):
    """AudD's music recognition API, with the user's own API token."""

    name = "AudD"

    def __init__(self, http_session: aiohttp.ClientSession, api_token: str) -> None:
        """
        Initialize the service.

        :param http_session: The HTTP session of the server, for the requests to the service.
        :param api_token: The API token of the user's AudD account.
        """
        super().__init__(http_session)
        self._api_token = api_token

    async def recognize(self, wav: bytes) -> Recognition | None:
        """
        Return the song in a sample, None when AudD found none.

        :param wav: The sample: a mono 16-bit WAV file.
        """
        form = aiohttp.FormData()
        form.add_field("api_token", self._api_token)
        form.add_field("return", AUDD_RETURN)
        form.add_field("file", wav, filename="sample.wav", content_type="audio/wav")
        answer = await _request_json(
            self._http_session.post(
                AUDD_URL,
                data=form,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS),
            )
        )
        return parse_audd_answer(answer)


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


def parse_audd_answer(answer: dict[str, Any]) -> Recognition | None:
    """
    Return the song in an answer of AudD, None when it holds no match.

    :param answer: The JSON answer of AudD's recognition endpoint.
    :raises LoginFailed: When AudD refuses the API token.
    :raises RateLimited: When the account has no requests left.
    :raises ResourceTemporarilyUnavailable: For any other error AudD reports.
    """
    status = answer.get("status")
    if status == "error":
        # an error may carry a result with a notice in place of a song: it is never read
        error = answer.get("error")
        if not isinstance(error, dict):
            error = {}
        code = error.get("error_code")
        message = str(error.get("error_message") or "unknown error")
        if code in AUDD_BAD_TOKEN:
            msg = f"AudD refused the API token: {message}"
            raise LoginFailed(msg)
        if code == AUDD_LIMIT_REACHED:
            msg = f"AudD account is over its request limit: {message}"
            raise RateLimited(msg, backoff_time=QUOTA_COOLDOWN_SECONDS)
        msg = f"AudD error {code}: {message}"
        raise ResourceTemporarilyUnavailable(msg)
    if status != "success":
        msg = "AudD answered without a status"
        raise ResourceTemporarilyUnavailable(msg)
    song = answer.get("result")
    if not isinstance(song, dict) or not song.get("title"):
        return None
    apple_music = song.get("apple_music")
    if not isinstance(apple_music, dict):
        apple_music = {}
    spotify = song.get("spotify")
    if not isinstance(spotify, dict):
        spotify = {}
    duration_ms = apple_music.get("durationInMillis") or spotify.get("duration_ms")
    started_at = _seconds_of_timecode(song.get("timecode"))
    return Recognition(
        title=str(song["title"]),
        artist=str(song["artist"]) if song.get("artist") else None,
        album=str(song["album"]) if song.get("album") else None,
        image_url=_apple_music_artwork(apple_music) or _spotify_artwork(spotify),
        # the timecode is where the sample starts in the song; at times AudD gives a moment
        # later in the sample instead, and the position is then up to its length ahead
        position=started_at + SAMPLE_SECONDS if started_at is not None else None,
        duration=duration_ms / 1000
        if isinstance(duration_ms, int | float) and duration_ms
        else None,
        identity=f"audd:{song['song_link']}" if song.get("song_link") else None,
    )


def _seconds_of_timecode(timecode: Any) -> float | None:
    """
    Return a position AudD gives as MM:SS or HH:MM:SS in seconds, None when it is neither.

    :param timecode: The timecode of a recognised song.
    """
    if not isinstance(timecode, str):
        return None
    parts = timecode.split(":")
    if len(parts) not in (2, 3) or not all(part.isdecimal() for part in parts):
        return None
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + int(part)
    return float(seconds)


def _apple_music_artwork(apple_music: dict[str, Any]) -> str | None:
    """
    Return the address of a song's cover art on Apple Music, None when the answer has none.

    :param apple_music: What AudD found of the song on Apple Music.
    """
    artwork = apple_music.get("artwork")
    if not isinstance(artwork, dict) or not artwork.get("url"):
        return None
    # Apple gives a template for any size, and the size of the original
    original = [
        artwork[side]
        for side in ("width", "height")
        if isinstance(artwork.get(side), int) and artwork[side] > 0
    ]
    pixels = str(min([AUDD_ARTWORK_PIXELS, *original]))
    return str(artwork["url"]).replace("{w}", pixels).replace("{h}", pixels)


def _spotify_artwork(spotify: dict[str, Any]) -> str | None:
    """
    Return the address of a song's cover art on Spotify, None when the answer has none.

    :param spotify: What AudD found of the song on Spotify.
    """
    album = spotify.get("album")
    images = album.get("images") if isinstance(album, dict) else None
    if not isinstance(images, list):
        return None
    # the largest image comes first
    for image in images:
        if isinstance(image, dict) and image.get("url"):
            return str(image["url"])
    return None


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
