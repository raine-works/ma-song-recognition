"""The Song Recognition provider: names the song playing on a live source without metadata."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np
from music_assistant_models.config_entries import ConfigEntry, ConfigValueOption
from music_assistant_models.enums import ConfigEntryType, MediaType
from music_assistant_models.errors import (
    LoginFailed,
    MusicAssistantError,
    RateLimited,
    SetupFailedError,
)
from music_assistant_models.streamdetails import StreamMetadata

from music_assistant.helpers.throttle_retry import ThrottlerManager
from music_assistant.models.audio_analysis_provider import AudioAnalysisProvider

from .audio import is_supported_format, loudness_dbfs, resample, to_mono, to_wav
from .constants import (
    CONF_ACRCLOUD_ACCESS_KEY,
    CONF_ACRCLOUD_ACCESS_SECRET,
    CONF_ACRCLOUD_HOST,
    CONF_AUDD_API_TOKEN,
    CONF_SERVICE,
    SAMPLE_SECONDS,
    SERVICE_ACRCLOUD,
    SERVICE_AUDD,
    SERVICE_SHAZAM,
    SILENCE_DBFS,
)
from .schedule import RecognitionSchedule
from .services import (
    AcrCloudService,
    AudDService,
    Recognition,
    RecognitionService,
    ShazamService,
)

if TYPE_CHECKING:
    from music_assistant_models.config_entries import ProviderConfig
    from music_assistant_models.enums import ProviderFeature
    from music_assistant_models.media_items import AudioFormat
    from music_assistant_models.provider import ProviderManifest
    from music_assistant_models.streamdetails import StreamDetails

    from music_assistant.mass import MusicAssistant


@dataclass
class _SourceSession:
    """What the provider keeps of one live source while it plays."""

    audio_format: AudioFormat
    schedule: RecognitionSchedule = field(default_factory=RecognitionSchedule)
    # the last seconds of audio, mono at the recognition sample rate, one array per second
    seconds: deque[np.ndarray] = field(default_factory=lambda: deque(maxlen=SAMPLE_SECONDS))
    attempt: asyncio.Task[None] | None = None
    shown: Recognition | None = None
    shown_metadata: StreamMetadata | None = None
    # set when the source no longer takes what the provider reports
    stopped: bool = False


class SongRecognitionProvider(AudioAnalysisProvider):
    """
    Recognise the songs on a live source, such as a turntable, and show them as its metadata.

    Every so often a short sample of the source goes to the chosen recognition service; what
    it names is shown on the players that play the source. Nothing is stored.
    """

    media_types = frozenset({MediaType.AUDIO_SOURCE})

    def __init__(
        self,
        mass: MusicAssistant,
        manifest: ProviderManifest,
        config: ProviderConfig,
        supported_features: set[ProviderFeature] | None = None,
    ) -> None:
        """Initialize the provider with no live source followed yet."""
        super().__init__(mass, manifest, config, supported_features)
        self._source_sessions: dict[str, _SourceSession] = {}
        self._credentials_refused = False
        # one request every 10 seconds at the very most, shared by all sources: Shazam answers
        # a quick burst with HTTP 429. A sample is stale by the time a retry could go out, so
        # there is none
        self.throttler = ThrottlerManager(rate_limit=1, period=10, retry_attempts=1)

    async def handle_async_init(self) -> None:
        """
        Set up the chosen recognition service.

        :raises SetupFailedError: When ACRCloud is chosen without its credentials, or AudD
            without its API token.
        """
        self._service = self._create_service()

    async def get_config_entries(self) -> tuple[ConfigEntry, ...]:
        """Return the settings of the provider."""
        return (
            ConfigEntry(
                key=CONF_SERVICE,
                type=ConfigEntryType.STRING,
                default_value=SERVICE_SHAZAM,
                required=True,
                options=[
                    ConfigValueOption(value=SERVICE_SHAZAM),
                    ConfigValueOption(value=SERVICE_ACRCLOUD),
                    ConfigValueOption(value=SERVICE_AUDD),
                ],
            ),
            ConfigEntry(
                key=CONF_ACRCLOUD_HOST,
                type=ConfigEntryType.STRING,
                default_value=None,
                required=False,
                depends_on=CONF_SERVICE,
                depends_on_value=SERVICE_ACRCLOUD,
            ),
            ConfigEntry(
                key=CONF_ACRCLOUD_ACCESS_KEY,
                type=ConfigEntryType.STRING,
                default_value=None,
                required=False,
                depends_on=CONF_SERVICE,
                depends_on_value=SERVICE_ACRCLOUD,
            ),
            ConfigEntry(
                key=CONF_ACRCLOUD_ACCESS_SECRET,
                type=ConfigEntryType.SECURE_STRING,
                default_value=None,
                required=False,
                depends_on=CONF_SERVICE,
                depends_on_value=SERVICE_ACRCLOUD,
            ),
            ConfigEntry(
                key=CONF_AUDD_API_TOKEN,
                type=ConfigEntryType.SECURE_STRING,
                default_value=None,
                required=False,
                depends_on=CONF_SERVICE,
                depends_on_value=SERVICE_AUDD,
            ),
        )

    async def process_pcm_chunk(self, session_id: str, pcm_chunk: bytes) -> None:
        """
        Take the next second of a live source's audio.

        :param session_id: The analysis session of the source.
        :param pcm_chunk: One second of the source's PCM audio.
        """
        session = self._source_sessions.get(session_id)
        if session is None or session.stopped:
            return
        mono = resample(to_mono(pcm_chunk, session.audio_format), session.audio_format.sample_rate)
        session.seconds.append(mono)
        start = session.schedule.on_second(silent=loudness_dbfs(mono) < SILENCE_DBFS)
        if not start or self._credentials_refused:
            return
        if session.attempt is not None and not session.attempt.done():
            return
        sample = np.concatenate(session.seconds)
        session.attempt = self.mass.create_task(
            self._attempt(session_id, session, sample, time.time())
        )

    async def cancel(self, session_id: str) -> None:
        """
        End the session of a live source that stopped playing.

        :param session_id: The analysis session of the source.
        """
        session = self._source_sessions.pop(session_id, None)
        if session is not None and session.attempt is not None:
            session.attempt.cancel()
        await super().cancel(session_id)

    async def _start_analysis(
        self,
        session_id: str,
        streamdetails: StreamDetails,
        audio_format: AudioFormat,
    ) -> bool:
        """
        Follow a live source that starts playing.

        :param session_id: The analysis session of the source.
        :param streamdetails: The stream details of the source.
        :param audio_format: The PCM format of the source's audio.
        """
        if self._credentials_refused:
            return False
        if not is_supported_format(audio_format):
            self.logger.debug(
                "Not following %s: its audio format %s is not supported",
                streamdetails.uri,
                audio_format.content_type,
            )
            return False
        self._source_sessions[session_id] = _SourceSession(audio_format=audio_format)
        self.logger.debug("Following %s with %s", streamdetails.uri, self._service.name)
        return True

    async def _finalize(self, session_id: str) -> None:
        """Store nothing: a live source gets no finalize, and nothing of it is kept."""
        self._source_sessions.pop(session_id, None)

    async def _attempt(
        self,
        session_id: str,
        session: _SourceSession,
        sample: np.ndarray,
        captured_at: float,
    ) -> None:
        """
        Send a sample to the service and show the song it names.

        :param session_id: The analysis session of the source.
        :param session: What the provider keeps of the source.
        :param sample: The last seconds of the source, mono at the recognition sample rate.
        :param captured_at: When the sample ended, as a UTC timestamp.
        """
        recognition = await self._recognize(session, sample)
        if recognition is None:
            return
        session.schedule.on_recognized(recognition)
        same_song = session.shown is not None and session.shown.key == recognition.key
        if not same_song:
            self.logger.info(
                "Recognised %s - %s with %s",
                recognition.artist,
                recognition.title,
                self._service.name,
            )
        metadata = await self._stream_metadata(
            recognition, captured_at, session.shown_metadata if same_song else None
        )
        if session.stopped or session_id not in self._source_sessions:
            return
        if not self.report_stream_metadata(session_id, metadata):
            # the source has metadata of its own, or stopped: stop sending its audio
            session.stopped = True
            return
        session.shown = recognition
        session.shown_metadata = metadata

    async def _recognize(self, session: _SourceSession, sample: np.ndarray) -> Recognition | None:
        """
        Return the song the service names in a sample, None when there is none to show.

        Plans the next attempt of the source when there is none, as the song does otherwise.

        :param session: What the provider keeps of the source.
        :param sample: The last seconds of the source, mono at the recognition sample rate.
        """
        if (cooldown := self.throttler.cooldown_remaining) > 0:
            # the service asked every source to wait: try again once it is over
            session.schedule.on_failure(cooldown)
            return None
        recognition: Recognition | None = None
        try:
            async with self.throttler.acquire():
                recognition = await self._service.recognize(to_wav(sample))
        except LoginFailed as err:
            self._credentials_refused = True
            # a refused key is no fault of the code: its traceback says nothing
            self.logger.error("%s; recognition is off until the settings change", err)  # noqa: TRY400
        except RateLimited as err:
            self.throttler.set_cooldown(err.backoff_time)
            self.logger.warning(
                "%s refused the request, waiting %ss: %s",
                self._service.name,
                err.backoff_time,
                err,
            )
            session.schedule.on_failure(err.backoff_time)
        except MusicAssistantError as err:
            self.logger.debug("Recognition with %s failed: %s", self._service.name, err)
            session.schedule.on_failure()
        except Exception:
            # whatever fails, the source must get its next attempt
            self.logger.warning(
                "Recognition with %s failed unexpectedly", self._service.name, exc_info=True
            )
            session.schedule.on_failure()
        else:
            if recognition is None:
                self.logger.debug("%s found no song in the sample", self._service.name)
                session.schedule.on_no_match()
        return recognition

    async def _stream_metadata(
        self,
        recognition: Recognition,
        captured_at: float,
        shown: StreamMetadata | None,
    ) -> StreamMetadata:
        """
        Return the metadata to show for a recognised song.

        :param recognition: The song the service named.
        :param captured_at: When the sample ended, as a UTC timestamp.
        :param shown: The metadata shown for this same song already, None for a new song.
        """
        image_url = recognition.image_url
        uri: str | None = None
        if image_url is None and shown is not None:
            # the song was looked up when it was first recognised
            image_url, uri = shown.image_url, shown.uri
        elif image_url is None:
            image_url, uri = await self._find_in_music_providers(recognition)
        elapsed: int | None = None
        if recognition.position is not None:
            elapsed = round(recognition.position + (time.time() - captured_at))
        return StreamMetadata(
            title=recognition.title,
            artist=recognition.artist,
            album=recognition.album,
            image_url=image_url,
            duration=round(recognition.duration) if recognition.duration else None,
            uri=uri,
            elapsed_time=elapsed,
            elapsed_time_last_updated=time.time() if elapsed is not None else None,
        )

    async def _find_in_music_providers(
        self, recognition: Recognition
    ) -> tuple[str | None, str | None]:
        """
        Return the cover art and URI of a recognised song from the user's own music providers.

        :param recognition: The song the service named, without cover art.
        """
        try:
            track = await self.mass.music.get_track_by_name(
                recognition.title, recognition.artist, recognition.album
            )
            if track is None and recognition.album:
                track = await self.mass.music.get_track_by_name(
                    recognition.title, recognition.artist
                )
            if track is None:
                return None, None
            return await self.mass.metadata.get_image_url_for_item(track), track.uri
        except (MusicAssistantError, TimeoutError) as err:
            self.logger.debug("Looking up %s in the music providers failed: %s", recognition, err)
            return None, None

    def _create_service(self) -> RecognitionService:
        """
        Return the recognition service the settings choose.

        :raises SetupFailedError: When ACRCloud is chosen without its credentials, or AudD
            without its API token.
        """
        service = self.config.get_value(CONF_SERVICE)
        if service == SERVICE_AUDD:
            return self._create_audd_service()
        if service != SERVICE_ACRCLOUD:
            return ShazamService(self.mass.http_session)
        host = self.config.get_value(CONF_ACRCLOUD_HOST)
        access_key = self.config.get_value(CONF_ACRCLOUD_ACCESS_KEY)
        access_secret = self.config.get_value(CONF_ACRCLOUD_ACCESS_SECRET)
        if not (
            isinstance(host, str)
            and host.strip()
            and isinstance(access_key, str)
            and access_key.strip()
            and isinstance(access_secret, str)
            and access_secret
        ):
            msg = "ACRCloud needs the host, access key and access secret of your project"
            raise SetupFailedError(
                msg,
                translation_key="acrcloud_credentials_missing",
                translation_owner=self.translation_owner,
            )
        return AcrCloudService(self.mass.http_session, host, access_key.strip(), access_secret)

    def _create_audd_service(self) -> AudDService:
        """
        Return AudD with the API token of the settings.

        :raises SetupFailedError: When the settings hold no API token.
        """
        api_token = self.config.get_value(CONF_AUDD_API_TOKEN)
        if not (isinstance(api_token, str) and api_token.strip()):
            msg = "AudD needs the API token of your account"
            raise SetupFailedError(
                msg,
                translation_key="audd_api_token_missing",
                translation_owner=self.translation_owner,
            )
        return AudDService(self.mass.http_session, api_token.strip())
