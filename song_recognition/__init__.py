"""Song Recognition: names the songs on live sources without metadata, such as a turntable."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .provider import SongRecognitionProvider

if TYPE_CHECKING:
    from music_assistant_models.config_entries import ProviderConfig
    from music_assistant_models.enums import ProviderFeature
    from music_assistant_models.provider import ProviderManifest

    from music_assistant.mass import MusicAssistant

SUPPORTED_FEATURES: set[ProviderFeature] = set()


async def setup(
    mass: MusicAssistant,
    manifest: ProviderManifest,
    config: ProviderConfig,
) -> SongRecognitionProvider:
    """
    Set up the provider.

    :param mass: The Music Assistant server.
    :param manifest: The manifest of the provider.
    :param config: The settings of this instance of the provider.
    """
    return SongRecognitionProvider(mass, manifest, config, SUPPORTED_FEATURES)
