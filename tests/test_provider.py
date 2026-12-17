"""Tests of the provider, loaded by a real server and fed the audio of a live source."""

import asyncio
from typing import Any, cast

import numpy as np
import pytest
from music_assistant_models.enums import ContentType, MediaType, ProviderTier
from music_assistant_models.errors import LoginFailed, RateLimited
from music_assistant_models.media_items import AudioFormat
from music_assistant_models.streamdetails import StreamDetails, StreamMetadata

from music_assistant.mass import MusicAssistant
from song_recognition.constants import (
    CONF_ACRCLOUD_ACCESS_KEY,
    CONF_ACRCLOUD_ACCESS_SECRET,
    CONF_ACRCLOUD_HOST,
    CONF_AUDD_API_TOKEN,
    CONF_SERVICE,
    SAMPLE_SECONDS,
    SERVICE_ACRCLOUD,
    SERVICE_AUDD,
)
from song_recognition.provider import SongRecognitionProvider
from song_recognition.services import (
    AcrCloudService,
    AudDService,
    Recognition,
    RecognitionService,
)
from tests import DOMAIN

AUDIO_FORMAT = AudioFormat(
    content_type=ContentType.PCM_S16LE, sample_rate=48000, bit_depth=16, channels=2
)


class _FakeService(RecognitionService):
    """A recognition service that answers from a list, recording the samples it got."""

    name = "Fake"

    def __init__(self, *answers: Recognition | Exception | None) -> None:
        self.answers = list(answers)
        self.samples: list[bytes] = []

    async def recognize(self, wav: bytes) -> Recognition | None:
        self.samples.append(wav)
        answer = self.answers.pop(0) if self.answers else None
        if isinstance(answer, Exception):
            raise answer
        return answer


async def _provider(mass: MusicAssistant) -> SongRecognitionProvider:
    """Add the provider to the server and return it."""
    step = await mass.config.setup_provider(DOMAIN)
    assert step.result is not None
    provider = mass.get_provider(step.result["instance_id"])
    # the server imports the provider as a module of its own, so its classes are not the
    # ones the tests import: compare by name
    assert type(provider).__name__ == SongRecognitionProvider.__name__
    return cast("SongRecognitionProvider", provider)


def _record_reports(
    provider: SongRecognitionProvider, monkeypatch: pytest.MonkeyPatch, *, accept: bool = True
) -> list[StreamMetadata]:
    """Record what the provider reports instead of handing it to a player."""
    reports: list[StreamMetadata] = []

    def report(_session_id: str, metadata: StreamMetadata) -> bool:
        reports.append(metadata)
        return accept

    monkeypatch.setattr(provider, "report_stream_metadata", report)
    return reports


def _streamdetails() -> StreamDetails:
    return StreamDetails(
        provider="sendspin",
        item_id="turntable",
        audio_format=AUDIO_FORMAT,
        media_type=MediaType.AUDIO_SOURCE,
    )


def _second(*, loud: bool = True) -> bytes:
    """Return one second of stereo noise, or of near silence, in the source's format."""
    rng = np.random.default_rng(1)
    level = 0.3 if loud else 0.0005
    frames = rng.uniform(-level, level, AUDIO_FORMAT.sample_rate * 2)
    return (frames * 32767).astype("<i2").tobytes()


async def _feed(
    provider: SongRecognitionProvider, session_id: str, seconds: int, *, loud: bool = True
) -> None:
    """Feed seconds of audio and wait for the attempts they start."""
    for _ in range(seconds):
        await provider.process_pcm_chunk(session_id, _second(loud=loud))
        session = provider._source_sessions.get(session_id)  # noqa: SLF001
        if session is not None and session.attempt is not None:
            await session.attempt


async def _reloaded(mass: MusicAssistant, old: SongRecognitionProvider) -> Any:
    """Wait for the server to reload a provider after its settings changed, return the new one."""
    async with asyncio.timeout(10):
        # the server signals no event for one provider instance: poll it
        while (current := mass.get_provider(old.instance_id)) is old:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    # a failed load leaves no instance at first and records the error afterwards
    await asyncio.sleep(0.2)
    return mass.get_provider(old.instance_id) or current


async def test_provider_loads(mass: MusicAssistant) -> None:
    """The server loads the provider from this repository as a community provider."""
    assert mass.get_provider_manifest(DOMAIN).tier == ProviderTier.COMMUNITY


async def test_follows_live_sources_only(mass: MusicAssistant) -> None:
    """The provider is offered live sources only, never tracks or radio."""
    provider = await _provider(mass)
    assert provider.media_types == frozenset({MediaType.AUDIO_SOURCE})


async def test_recognised_song_is_reported(
    mass: MusicAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One sample into the music, the song the service names is shown on the source."""
    provider = await _provider(mass)
    song = Recognition(
        title="So What",
        artist="Miles Davis",
        album="Kind of Blue",
        image_url="https://img/hq.jpg",
        position=52.0,
        duration=562.0,
        identity="x:1",
    )
    service = _FakeService(song)
    provider._service = service  # noqa: SLF001
    reports = _record_reports(provider, monkeypatch)
    assert await provider.start_analysis("s1", _streamdetails(), AUDIO_FORMAT)

    await _feed(provider, "s1", 3, loud=False)
    assert service.samples == []
    await _feed(provider, "s1", SAMPLE_SECONDS)

    assert len(service.samples) == 1
    assert len(reports) == 1
    shown = reports[0]
    assert (shown.title, shown.artist, shown.album) == ("So What", "Miles Davis", "Kind of Blue")
    assert shown.image_url == "https://img/hq.jpg"
    assert shown.duration == 562
    assert shown.elapsed_time is not None
    assert 52 <= shown.elapsed_time <= 54
    # the sample is the last 10 seconds, mono 16-bit at 16 kHz
    assert len(service.samples[0]) == 44 + SAMPLE_SECONDS * 16000 * 2


async def test_song_without_art_is_looked_up_once(
    mass: MusicAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cover art missing from the service comes from the music providers, once per song."""
    provider = await _provider(mass)
    song = Recognition(title="Hello", artist="Adele", position=10.0, identity="acr:1")
    provider._service = _FakeService(song, song)  # noqa: SLF001
    reports = _record_reports(provider, monkeypatch)
    lookups: list[tuple[Any, ...]] = []

    async def lookup(*args: Any) -> None:
        lookups.append(args)

    monkeypatch.setattr(mass.music, "get_track_by_name", lookup)
    assert await provider.start_analysis("s1", _streamdetails(), AUDIO_FORMAT)
    # the first attempt, then the recheck a minute later for a song of unknown length
    await _feed(provider, "s1", SAMPLE_SECONDS + 60)

    assert len(reports) == 2
    assert lookups == [("Hello", "Adele", None)]
    assert reports[0].image_url is None


async def test_no_match_reports_nothing(
    mass: MusicAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sample the service cannot name shows nothing and is tried again later."""
    provider = await _provider(mass)
    service = _FakeService(None)
    provider._service = service  # noqa: SLF001
    reports = _record_reports(provider, monkeypatch)
    assert await provider.start_analysis("s1", _streamdetails(), AUDIO_FORMAT)
    await _feed(provider, "s1", SAMPLE_SECONDS + 5)
    assert reports == []
    assert len(service.samples) == 1


async def test_source_with_own_metadata_stops_recognition(
    mass: MusicAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once a report is refused, the source's audio is no longer sent anywhere."""
    provider = await _provider(mass)
    service = _FakeService(*[Recognition(title="Song")] * 5)
    provider._service = service  # noqa: SLF001
    _record_reports(provider, monkeypatch, accept=False)
    assert await provider.start_analysis("s1", _streamdetails(), AUDIO_FORMAT)
    await _feed(provider, "s1", SAMPLE_SECONDS + 200)
    assert len(service.samples) == 1


async def test_unexpected_error_keeps_recognising(
    mass: MusicAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An attempt that fails in an unexpected way is tried again, and a later one still reports."""
    provider = await _provider(mass)
    service = _FakeService(RuntimeError("boom"), Recognition(title="Song"))
    provider._service = service  # noqa: SLF001
    reports = _record_reports(provider, monkeypatch)
    assert await provider.start_analysis("s1", _streamdetails(), AUDIO_FORMAT)
    await _feed(provider, "s1", SAMPLE_SECONDS + 70)
    assert len(service.samples) == 2
    assert [report.title for report in reports] == ["Song"]


async def test_rate_limit_holds_every_source_back(
    mass: MusicAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A service that asks to wait gets no request from any source until the wait is over."""
    provider = await _provider(mass)
    service = _FakeService(RateLimited("slow down", backoff_time=300))
    provider._service = service  # noqa: SLF001
    _record_reports(provider, monkeypatch)
    assert await provider.start_analysis("s1", _streamdetails(), AUDIO_FORMAT)
    assert await provider.start_analysis("s2", _streamdetails(), AUDIO_FORMAT)
    await _feed(provider, "s1", SAMPLE_SECONDS)
    assert provider.throttler.cooldown_remaining > 0
    await _feed(provider, "s2", SAMPLE_SECONDS + 100)
    assert len(service.samples) == 1


async def test_refused_credentials_turn_recognition_off(
    mass: MusicAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refused credentials stop all requests, and new sources are no longer followed."""
    provider = await _provider(mass)
    service = _FakeService(LoginFailed("bad key"))
    provider._service = service  # noqa: SLF001
    _record_reports(provider, monkeypatch)
    assert await provider.start_analysis("s1", _streamdetails(), AUDIO_FORMAT)
    await _feed(provider, "s1", SAMPLE_SECONDS + 200)
    assert len(service.samples) == 1
    assert not await provider.start_analysis("s2", _streamdetails(), AUDIO_FORMAT)


async def test_unsupported_format_is_declined(mass: MusicAssistant) -> None:
    """A source whose audio the provider cannot read is not followed."""
    provider = await _provider(mass)
    mp3 = AudioFormat(content_type=ContentType.MP3)
    assert not await provider.start_analysis("s1", _streamdetails(), mp3)


async def test_stopped_source_cancels_its_attempt(mass: MusicAssistant) -> None:
    """A source that stops playing drops its running attempt."""
    provider = await _provider(mass)
    started = asyncio.Event()

    class _SlowService(_FakeService):
        async def recognize(self, wav: bytes) -> Recognition | None:
            started.set()
            await asyncio.sleep(60)
            return None

    provider._service = _SlowService()  # noqa: SLF001
    assert await provider.start_analysis("s1", _streamdetails(), AUDIO_FORMAT)
    for _ in range(SAMPLE_SECONDS):
        await provider.process_pcm_chunk("s1", _second())
    session = provider._source_sessions["s1"]  # noqa: SLF001
    await started.wait()
    await provider.cancel("s1")
    assert session.attempt is not None
    with pytest.raises(asyncio.CancelledError):
        await session.attempt
    assert "s1" not in provider._source_sessions  # noqa: SLF001


async def test_acrcloud_without_credentials_fails_to_load(mass: MusicAssistant) -> None:
    """ACRCloud chosen without its credentials leaves the provider unloaded, saying why."""
    provider = await _provider(mass)
    await mass.config.save_provider_config(
        DOMAIN, {CONF_SERVICE: SERVICE_ACRCLOUD}, instance_id=provider.instance_id
    )
    assert await _reloaded(mass, provider) is None
    config = await mass.config.get_provider_config(provider.instance_id)
    assert config.last_error is not None
    assert config.last_error.translation_key == "acrcloud_credentials_missing"


async def test_acrcloud_with_credentials_loads(mass: MusicAssistant) -> None:
    """ACRCloud with its credentials loads with that service."""
    provider = await _provider(mass)
    await mass.config.save_provider_config(
        DOMAIN,
        {
            CONF_SERVICE: SERVICE_ACRCLOUD,
            CONF_ACRCLOUD_HOST: "identify-eu-west-1.acrcloud.com",
            CONF_ACRCLOUD_ACCESS_KEY: "key",
            CONF_ACRCLOUD_ACCESS_SECRET: "secret",
        },
        instance_id=provider.instance_id,
    )
    reloaded = await _reloaded(mass, provider)
    assert type(reloaded).__name__ == SongRecognitionProvider.__name__
    assert type(reloaded._service).__name__ == AcrCloudService.__name__  # noqa: SLF001


async def test_audd_without_token_fails_to_load(mass: MusicAssistant) -> None:
    """AudD chosen without its API token leaves the provider unloaded, saying why."""
    provider = await _provider(mass)
    await mass.config.save_provider_config(
        DOMAIN, {CONF_SERVICE: SERVICE_AUDD}, instance_id=provider.instance_id
    )
    assert await _reloaded(mass, provider) is None
    config = await mass.config.get_provider_config(provider.instance_id)
    assert config.last_error is not None
    assert config.last_error.translation_key == "audd_api_token_missing"


async def test_audd_with_token_loads(mass: MusicAssistant) -> None:
    """AudD with its API token loads with that service."""
    provider = await _provider(mass)
    await mass.config.save_provider_config(
        DOMAIN,
        {CONF_SERVICE: SERVICE_AUDD, CONF_AUDD_API_TOKEN: "token"},
        instance_id=provider.instance_id,
    )
    reloaded = await _reloaded(mass, provider)
    assert type(reloaded).__name__ == SongRecognitionProvider.__name__
    assert type(reloaded._service).__name__ == AudDService.__name__  # noqa: SLF001
