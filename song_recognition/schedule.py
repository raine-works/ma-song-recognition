"""When to send the next sample of a live source, counted in seconds of its audio."""

from __future__ import annotations

from dataclasses import dataclass, field

from .constants import (
    FAILURE_RETRY_SECONDS,
    GAP_SECONDS,
    MIN_SECONDS_BETWEEN_ATTEMPTS,
    NO_MATCH_BACKOFF_SECONDS,
    RECHECK_SECONDS_UNKNOWN_LENGTH,
    SAMPLE_SECONDS,
    SECONDS_AFTER_EXPECTED_END,
)
from .services import Recognition


@dataclass
class RecognitionSchedule:
    """
    Decide, second by second, when a live source gets its next recognition attempt.

    The first attempt comes once a full sample of sound has been heard. A recognised song is
    checked again just after it should end, or every minute when its length is unknown. A gap
    in the sound, such as between two tracks of a record, brings the next attempt forward to
    one full sample into the sound that follows. Attempts that find nothing back off.
    """

    # seconds of audio heard so far, and the second the next attempt is due at (None while
    # nothing is due: before the first sound, and while an attempt runs)
    position: int = 0
    next_attempt_at: int | None = None
    last_attempt_at: int | None = None
    sound_seconds: int = 0
    in_gap: bool = True
    silent_run: int = 0
    no_match_count: int = field(default=0)

    def on_second(self, *, silent: bool) -> bool:
        """
        Take the next second of audio and return whether an attempt starts now.

        :param silent: Whether this second was quiet enough to count as a gap.
        """
        self.position += 1
        if silent:
            self.silent_run += 1
            if self.silent_run >= GAP_SECONDS:
                self.in_gap = True
                self.sound_seconds = 0
            return False
        self.silent_run = 0
        if self.in_gap:
            self.in_gap = False
            # what follows a gap is likely a new track: hear a full sample of it first, this
            # second being its first
            self._due_in(SAMPLE_SECONDS - 1)
        self.sound_seconds += 1
        if self.next_attempt_at is None or self.position < self.next_attempt_at:
            return False
        if self.sound_seconds < SAMPLE_SECONDS:
            return False
        if (
            self.last_attempt_at is not None
            and self.position - self.last_attempt_at < MIN_SECONDS_BETWEEN_ATTEMPTS
        ):
            return False
        self.last_attempt_at = self.position
        self.next_attempt_at = None
        return True

    def on_recognized(self, recognition: Recognition) -> None:
        """
        Plan the next attempt after a song was recognised.

        :param recognition: The song the attempt found.
        """
        self.no_match_count = 0
        remaining = recognition.remaining
        if remaining is None:
            self._due_in(RECHECK_SECONDS_UNKNOWN_LENGTH)
        else:
            self._due_in(max(MIN_SECONDS_BETWEEN_ATTEMPTS, remaining + SECONDS_AFTER_EXPECTED_END))

    def on_no_match(self) -> None:
        """Plan the next attempt after one that found nothing."""
        step = min(self.no_match_count, len(NO_MATCH_BACKOFF_SECONDS) - 1)
        self.no_match_count += 1
        self._due_in(NO_MATCH_BACKOFF_SECONDS[step])

    def on_failure(self, wait: float | None = None) -> None:
        """
        Plan the next attempt after one whose request failed.

        :param wait: Seconds the service asked to wait, when it did.
        """
        self._due_in(max(FAILURE_RETRY_SECONDS, round(wait or 0)))

    def _due_in(self, seconds: float) -> None:
        """Make the next attempt due the given seconds of audio from now."""
        self.next_attempt_at = self.position + round(seconds)
