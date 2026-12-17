# Troubleshooting

Set the provider's log level to **debug** in its settings to see each attempt: which source it follows, when a sample
goes out, what the service answered.

## Nothing shows

- **The source isn't followed.** The log says `Following <source> with <service>` when a source starts. Without it:
  the source doesn't allow audio analysis (for a Sendspin source, check the device's settings), or its audio format
  isn't PCM.
- **No sample has gone out yet.** The first one waits for 10 seconds of sound. A source whose sound stays below
  −48 dBFS counts as quiet: raise the input's level.
- **The service found nothing.** The log says `<service> found no song in the sample`. Rare pressings, live
  recordings, DJ mixes and classical music are matched less often; the provider keeps trying, less often each time.
  The services' music databases differ, so another one may know the song.
- **The source has metadata of its own.** The provider never replaces it.

## The wrong song shows, or the last one stays

- After a side ends, the last song stays until the next one is recognised or the source stops.
- A song recognised with Shazam, or with AudD when it isn't on Apple Music or Spotify, is checked again every minute,
  so a new song can take up to a minute to show, sooner when there's a gap between the tracks. Tracks that run into
  each other have no gap.

## Rate limits

`Shazam refused the request, waiting 300s` (or ACRCloud, or AudD) means the service asked to slow down: no source gets
a request until the wait is over. With Shazam this happens when many attempts go out in a short time, for example
from several servers on the same network. With ACRCloud, `over its quota` means the project's requests for the day or
plan are used up: the provider waits an hour before trying again. With AudD, `over its request limit` means the
account's requests are used up, and the provider waits an hour as well.

## Refused credentials

`ACRCloud refused the access key or secret` turns recognition off until the settings change. Check the host, the key
and the secret against the project in ACRCloud's console; the host must be the project's own.

`AudD refused the API token` does the same. Check the token against the one on your
[AudD dashboard](https://dashboard.audd.io).

## Shazam stops working altogether

Shazam's app API isn't public and can change. If every attempt fails, check this repository's issues and releases
for a fix, and switch to ACRCloud or AudD meanwhile.
