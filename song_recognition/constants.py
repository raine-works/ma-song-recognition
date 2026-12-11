"""Constants of the Song Recognition provider."""

from __future__ import annotations

from typing import Final

CONF_SERVICE: Final = "service"
CONF_ACRCLOUD_HOST: Final = "acrcloud_host"
CONF_ACRCLOUD_ACCESS_KEY: Final = "acrcloud_access_key"
CONF_ACRCLOUD_ACCESS_SECRET: Final = "acrcloud_access_secret"  # noqa: S105 - a settings key
CONF_AUDD_API_TOKEN: Final = "audd_api_token"  # noqa: S105 - a settings key

SERVICE_SHAZAM: Final = "shazam"
SERVICE_ACRCLOUD: Final = "acrcloud"
SERVICE_AUDD: Final = "audd"

# the recognition services work on mono audio at this rate, and a sample this long
SAMPLE_RATE: Final = 16000
SAMPLE_SECONDS: Final = 10

# Seconds of a source's audio, never wall time: the schedule follows the record, so a
# source that drops audio for a while does not burn requests on what it did not hear.
# Shortest time between two requests for one source, whatever asks for it.
MIN_SECONDS_BETWEEN_ATTEMPTS: Final = 15
# A known track is checked again this long after it should have ended.
SECONDS_AFTER_EXPECTED_END: Final = 4
# A track of unknown length is checked again this often, to notice the next one.
RECHECK_SECONDS_UNKNOWN_LENGTH: Final = 60
# Waits after attempts that found nothing, one after another; the last one repeats.
NO_MATCH_BACKOFF_SECONDS: Final = (20, 40, 60, 120)
# Wait after a failed request (network, service error).
FAILURE_RETRY_SECONDS: Final = 60

# A second quieter than this counts as a gap: the run-out between two tracks of a record,
# or the end of a side. Groove noise of a record usually sits well below it.
SILENCE_DBFS: Final = -48.0
# Quiet seconds in a row that make a gap; a single one is a quiet passage of the music.
GAP_SECONDS: Final = 2

# Requests to a service stay well below what it allows; a cooldown it asks for holds every
# source of this provider back.
REQUEST_TIMEOUT_SECONDS: Final = 20
RATE_LIMIT_COOLDOWN_SECONDS: Final = 300
QUOTA_COOLDOWN_SECONDS: Final = 3600
