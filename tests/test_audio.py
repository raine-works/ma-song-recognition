"""Tests of turning a source's PCM audio into recognition samples."""

import io
import wave

import numpy as np
import pytest
from music_assistant_models.enums import ContentType
from music_assistant_models.media_items import AudioFormat

from song_recognition.audio import (
    is_supported_format,
    loudness_dbfs,
    resample,
    to_mono,
    to_wav,
)
from song_recognition.constants import SAMPLE_RATE


def _stereo(left: float, right: float, frames: int = 4) -> np.ndarray:
    """Return interleaved stereo float frames with constant left and right values."""
    return np.tile(np.array([left, right], dtype=np.float64), frames)


@pytest.mark.parametrize(
    ("content_type", "bit_depth", "dtype"),
    [
        (ContentType.PCM_S16LE, 16, "<i2"),
        (ContentType.PCM_S16BE, 16, ">i2"),
        (ContentType.PCM_S32LE, 32, "<i4"),
        (ContentType.PCM_F32LE, 32, "<f4"),
        (ContentType.PCM_F64LE, 64, "<f8"),
    ],
)
def test_to_mono_averages_channels(content_type: ContentType, bit_depth: int, dtype: str) -> None:
    """Each sample format comes out as the mean of its channels, scaled to -1..1."""
    audio_format = AudioFormat(content_type=content_type, bit_depth=bit_depth, channels=2)
    frames = _stereo(0.5, 0.0)
    if np.dtype(dtype).kind == "i":
        scale = float(1 << (np.dtype(dtype).itemsize * 8 - 1))
        raw = (frames * scale).astype(dtype).tobytes()
    else:
        raw = frames.astype(dtype).tobytes()
    mono = to_mono(raw, audio_format)
    assert mono.shape == (4,)
    assert np.allclose(mono, 0.25, atol=1e-4)


@pytest.mark.parametrize(
    ("content_type", "packed"),
    [
        # -0.5 and +0.25 of full scale, as packed 24-bit samples
        (ContentType.PCM_S24LE, bytes([0x00, 0x00, 0xC0, 0x00, 0x00, 0x20])),
        (ContentType.PCM_S24BE, bytes([0xC0, 0x00, 0x00, 0x20, 0x00, 0x00])),
    ],
)
def test_to_mono_reads_packed_24_bit(content_type: ContentType, packed: bytes) -> None:
    """Packed 24-bit samples keep their sign in either byte order."""
    audio_format = AudioFormat(content_type=content_type, bit_depth=24, channels=1)
    assert np.allclose(to_mono(packed, audio_format), [-0.5, 0.25])


def test_to_mono_drops_a_partial_frame() -> None:
    """A trailing partial frame is ignored rather than mixing channels up."""
    audio_format = AudioFormat(content_type=ContentType.PCM_F32LE, bit_depth=32, channels=2)
    raw = np.array([0.2, 0.4, 0.6], dtype="<f4").tobytes()
    assert np.allclose(to_mono(raw, audio_format), [0.3])


def test_unsupported_formats() -> None:
    """Formats the provider cannot read are refused up front, and when read anyway."""
    unsupported = AudioFormat(content_type=ContentType.MP3, channels=2)
    assert not is_supported_format(unsupported)
    assert not is_supported_format(AudioFormat(content_type=ContentType.PCM_S16LE, channels=0))
    assert is_supported_format(AudioFormat(content_type=ContentType.PCM_S24LE, channels=2))
    with pytest.raises(ValueError, match="unsupported"):
        to_mono(b"\x00\x00", unsupported)


@pytest.mark.parametrize("sample_rate", [16000, 22050, 44100, 48000, 96000])
def test_resample_keeps_length_and_tone(sample_rate: int) -> None:
    """One second at any rate becomes one second at the recognition rate, keeping a tone."""
    t = np.arange(sample_rate) / sample_rate
    tone = (0.5 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    out = resample(tone, sample_rate)
    assert abs(len(out) - SAMPLE_RATE) <= 1
    spectrum = np.abs(np.fft.rfft(out))
    peak_hz = np.argmax(spectrum) * SAMPLE_RATE / len(out)
    assert abs(peak_hz - 440) < 2


def test_resample_of_nothing() -> None:
    """No audio stays no audio."""
    assert len(resample(np.zeros(0, dtype=np.float32), 48000)) == 0


def test_loudness() -> None:
    """Full-scale square is 0 dBFS, half scale about -6, digital silence -inf."""
    assert loudness_dbfs(np.ones(100, dtype=np.float32)) == pytest.approx(0.0)
    assert loudness_dbfs(np.full(100, 0.5, dtype=np.float32)) == pytest.approx(-6.02, abs=0.01)
    assert loudness_dbfs(np.zeros(100, dtype=np.float32)) == float("-inf")
    assert loudness_dbfs(np.zeros(0, dtype=np.float32)) == float("-inf")


def test_to_wav_is_mono_16_bit_and_clips() -> None:
    """The sample is a mono 16-bit WAV at the recognition rate, clipped to full scale."""
    samples = np.array([0.0, 0.5, 2.0, -2.0], dtype=np.float32)
    with wave.open(io.BytesIO(to_wav(samples))) as wav:
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2
        assert wav.getframerate() == SAMPLE_RATE
        pcm = np.frombuffer(wav.readframes(4), dtype="<i2")
    assert pcm.tolist() == [0, 16383, 32767, -32767]
