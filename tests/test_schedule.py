"""Tests of when a live source gets its next recognition attempt."""

from song_recognition.constants import (
    FAILURE_RETRY_SECONDS,
    MIN_SECONDS_BETWEEN_ATTEMPTS,
    NO_MATCH_BACKOFF_SECONDS,
    RECHECK_SECONDS_UNKNOWN_LENGTH,
    SAMPLE_SECONDS,
    SECONDS_AFTER_EXPECTED_END,
)
from song_recognition.schedule import RecognitionSchedule
from song_recognition.services import Recognition


def _run(schedule: RecognitionSchedule, seconds: int, *, silent: bool = False) -> list[int]:
    """Feed seconds of audio and return the positions at which attempts started."""
    return [schedule.position for _ in range(seconds) if schedule.on_second(silent=silent)]


def test_first_attempt_after_a_full_sample_of_sound() -> None:
    """Silence before the music sends nothing; the attempt comes one sample into the sound."""
    schedule = RecognitionSchedule()
    assert _run(schedule, 30, silent=True) == []
    assert _run(schedule, 20) == [30 + SAMPLE_SECONDS]


def test_nothing_while_an_attempt_runs() -> None:
    """Once an attempt starts, no other one starts until its result plans the next."""
    schedule = RecognitionSchedule()
    assert _run(schedule, 300) == [SAMPLE_SECONDS]


def test_known_song_is_checked_just_after_it_ends() -> None:
    """A song with a known length is checked again just after its end."""
    schedule = RecognitionSchedule()
    _run(schedule, SAMPLE_SECONDS)
    schedule.on_recognized(Recognition(title="Song", position=40, duration=200))
    expected = SAMPLE_SECONDS + 160 + SECONDS_AFTER_EXPECTED_END
    assert _run(schedule, 400) == [expected]


def test_song_near_its_end_waits_the_minimum() -> None:
    """A song about to end is not checked again sooner than the minimum time between attempts."""
    schedule = RecognitionSchedule()
    _run(schedule, SAMPLE_SECONDS)
    schedule.on_recognized(Recognition(title="Song", position=199, duration=200))
    assert _run(schedule, 100) == [SAMPLE_SECONDS + MIN_SECONDS_BETWEEN_ATTEMPTS]


def test_song_of_unknown_length_is_checked_regularly() -> None:
    """Without a length, the song is checked again every so often."""
    schedule = RecognitionSchedule()
    _run(schedule, SAMPLE_SECONDS)
    schedule.on_recognized(Recognition(title="Song", position=40))
    assert _run(schedule, 200) == [SAMPLE_SECONDS + RECHECK_SECONDS_UNKNOWN_LENGTH]


def test_gap_brings_the_next_attempt_forward() -> None:
    """A gap between tracks makes the next attempt come one sample into the next track."""
    schedule = RecognitionSchedule()
    _run(schedule, SAMPLE_SECONDS)
    schedule.on_recognized(Recognition(title="Song", position=10, duration=300))
    _run(schedule, 60)
    _run(schedule, 3, silent=True)
    gap_end = schedule.position
    assert _run(schedule, 30) == [gap_end + SAMPLE_SECONDS]


def test_a_single_quiet_second_is_no_gap() -> None:
    """One quiet second inside the music does not count as a gap."""
    schedule = RecognitionSchedule()
    _run(schedule, SAMPLE_SECONDS)
    schedule.on_recognized(Recognition(title="Song", position=10, duration=300))
    _run(schedule, 30)
    _run(schedule, 1, silent=True)
    assert _run(schedule, 60) == []


def test_gap_right_after_an_attempt_respects_the_minimum() -> None:
    """Gaps never make attempts come closer together than the minimum."""
    schedule = RecognitionSchedule()
    _run(schedule, SAMPLE_SECONDS)
    first = schedule.position
    schedule.on_recognized(Recognition(title="Song", position=10, duration=300))
    # a quick gap and a sample of sound: due before the minimum has passed
    _run(schedule, 2, silent=True)
    assert schedule.position - first < MIN_SECONDS_BETWEEN_ATTEMPTS
    started = _run(schedule, 40)
    assert len(started) == 1
    assert started[0] - first >= MIN_SECONDS_BETWEEN_ATTEMPTS


def test_no_match_backs_off() -> None:
    """Attempts that find nothing wait longer each time, up to the last step."""
    schedule = RecognitionSchedule()
    _run(schedule, SAMPLE_SECONDS)
    waits = []
    for _ in range(len(NO_MATCH_BACKOFF_SECONDS) + 2):
        before = schedule.position
        schedule.on_no_match()
        started = _run(schedule, 500)
        waits.append(started[0] - before)
    last = NO_MATCH_BACKOFF_SECONDS[-1]
    assert waits == [*NO_MATCH_BACKOFF_SECONDS, last, last]


def test_match_resets_the_backoff() -> None:
    """After a match, the next miss starts the backoff over."""
    schedule = RecognitionSchedule()
    _run(schedule, SAMPLE_SECONDS)
    schedule.on_no_match()
    schedule.on_no_match()
    schedule.on_recognized(Recognition(title="Song"))
    assert schedule.no_match_count == 0


def test_failure_waits_at_least_the_retry_time_or_what_was_asked() -> None:
    """A failed request waits the retry time, or longer when the service asked for it."""
    schedule = RecognitionSchedule()
    _run(schedule, SAMPLE_SECONDS)
    schedule.on_failure()
    assert schedule.next_attempt_at == schedule.position + FAILURE_RETRY_SECONDS
    schedule.on_failure(wait=500)
    assert schedule.next_attempt_at == schedule.position + 500
