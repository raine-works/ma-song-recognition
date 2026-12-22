"""Turn the PCM audio of a live source into the short mono samples a recognition service takes."""

from __future__ import annotations

import io
import math
import wave
from typing import TYPE_CHECKING

import numpy as np
from music_assistant_models.enums import ContentType

from .constants import SAMPLE_RATE

if TYPE_CHECKING:
    from music_assistant_models.media_items import AudioFormat

_DTYPES: dict[ContentType, str] = {
    ContentType.PCM_S16LE: "<i2",
    ContentType.PCM_S32LE: "<i4",
    ContentType.PCM_F32LE: "<f4",
    ContentType.PCM_F64LE: "<f8",
    ContentType.PCM_S16BE: ">i2",
    ContentType.PCM_S32BE: ">i4",
}
_PACKED_24_BIT = {ContentType.PCM_S24LE: "little", ContentType.PCM_S24BE: "big"}


def is_supported_format(audio_format: AudioFormat) -> bool:
    """
    Return whether PCM audio in this format can be turned into samples.

    :param audio_format: The PCM format of the source's audio.
    """
    return (
        audio_format.content_type in _DTYPES or audio_format.content_type in _PACKED_24_BIT
    ) and audio_format.channels > 0


def to_mono(pcm_chunk: bytes, audio_format: AudioFormat) -> np.ndarray:
    """
    Return PCM audio as mono float samples from -1 to 1 at the format's sample rate.

    :param pcm_chunk: Raw PCM audio, whole frames only.
    :param audio_format: The PCM format of the audio.
    :raises ValueError: When the format is not supported.
    """
    content_type = audio_format.content_type
    samples: np.ndarray
    if (byte_order := _PACKED_24_BIT.get(content_type)) is not None:
        samples = _unpack_24_bit(pcm_chunk, byte_order) / float(1 << 23)
    elif (dtype := _DTYPES.get(content_type)) is not None:
        raw = np.frombuffer(pcm_chunk, dtype=np.dtype(dtype))
        if raw.dtype.kind == "f":
            samples = raw.astype(np.float32)
        else:
            samples = raw.astype(np.float32) / float(1 << (raw.dtype.itemsize * 8 - 1))
    else:
        msg = f"unsupported PCM format {content_type}"
        raise ValueError(msg)
    channels = audio_format.channels
    frames = len(samples) // channels
    mono: np.ndarray = samples[: frames * channels].reshape(frames, channels).mean(axis=1)
    return mono


def resample(samples: np.ndarray, sample_rate: int) -> np.ndarray:
    """
    Return mono samples at the sample rate the recognition services work at.

    :param samples: Mono float samples.
    :param sample_rate: Sample rate of the given samples.
    """
    if sample_rate == SAMPLE_RATE or len(samples) == 0:
        return samples
    ratio = sample_rate / SAMPLE_RATE
    if ratio >= 2:
        # a box filter as wide as the step keeps most of what lies above the new Nyquist
        # frequency out, which is enough for a fingerprint
        width = int(ratio)
        samples = np.convolve(samples, np.ones(width, dtype=np.float32) / width, mode="same")
    count = int(len(samples) / ratio)
    positions = np.arange(count, dtype=np.float64) * ratio
    resampled: np.ndarray = np.interp(positions, np.arange(len(samples)), samples)
    return resampled.astype(np.float32)


def loudness_dbfs(samples: np.ndarray) -> float:
    """
    Return the RMS level of mono samples in dBFS, -inf for digital silence.

    :param samples: Mono float samples.
    """
    if len(samples) == 0:
        return -math.inf
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    return 20 * math.log10(rms) if rms > 0 else -math.inf


def to_wav(samples: np.ndarray) -> bytes:
    """
    Return mono samples as a 16-bit WAV file at the recognition sample rate.

    :param samples: Mono float samples at the recognition sample rate.
    """
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm)
    return buffer.getvalue()


def _unpack_24_bit(pcm_chunk: bytes, byte_order: str) -> np.ndarray:
    """Return packed 24-bit samples as signed integers."""
    usable = len(pcm_chunk) - len(pcm_chunk) % 3
    raw = np.frombuffer(pcm_chunk[:usable], dtype=np.uint8).reshape(-1, 3).astype(np.int32)
    if byte_order == "little":
        value = raw[:, 0] | (raw[:, 1] << 8) | (raw[:, 2] << 16)
    else:
        value = raw[:, 2] | (raw[:, 1] << 8) | (raw[:, 0] << 16)
    return np.where(value & 0x800000, value - 0x1000000, value).astype(np.float32)
