# How it works

## Where it sits

Song Recognition is an **audio analysis provider**. When a player starts a live source that allows audio analysis,
Music Assistant starts an analysis session for it and hands the provider one second of the source's PCM audio at a
time, in real time, without waiting for it. The provider reports what it recognises with `report_stream_metadata()`,
and Music Assistant shows that on every player of the source, until it's replaced or the source stops. Nothing of the
session is stored: no result, no failure, no audio.

```
turntable → Sendspin source → Music Assistant ─┬─→ players (audio)
                                               └─→ Song Recognition: 1 s blocks
                                                     ├─ last 10 s, mono 16 kHz
                                                     ├─ schedule: send now?
                                                     └─ sample → Shazam / ACRCloud / AudD → title, artist, album, art
```

## Each second

`process_pcm_chunk` returns at once, as Music Assistant drops audio for a provider that falls behind:

1. The second is mixed to mono and resampled to 16 kHz (`audio.py`), and kept in a ring of the last 10 seconds.
2. Its loudness decides whether it's quiet (below −48 dBFS).
3. The schedule (`schedule.py`) says whether an attempt starts now. If it does, the last 10 seconds become a 16-bit
   WAV file and go to the service in a task of its own (`services.py`).

## When it sends a sample

The schedule counts seconds of the source's audio, not wall time: a source that drops audio for a while doesn't spend
requests on what it didn't hear.

| When | Next attempt |
| --- | --- |
| The source starts | Once 10 seconds of sound have been heard. |
| A gap: 2 or more quiet seconds in a row | 10 seconds into the sound that follows, as a gap on a record is usually the run-out between two tracks. A single quiet second is a quiet passage, not a gap. |
| A song with a known length was recognised (ACRCloud, and AudD for a song on Apple Music or Spotify) | 4 seconds after it should have ended. |
| A song of unknown length was recognised (Shazam gives none, AudD none for a song on neither) | A minute later, to notice the next song. |
| Nothing was recognised | After 20, 40, 60 and then every 120 seconds, starting over after a match. |
| The request failed | A minute later, or after the wait the service asked for if longer. |

Two attempts for one source are always at least 15 seconds apart, and only one runs at a time. Over all sources, the
provider sends at most one request every 10 seconds: Shazam answers a quick burst with HTTP 429.

So a side of a record costs about one request per track with ACRCloud or AudD, plus one per gap it noticed, and about
one a minute with Shazam.

## What it shows

- **Title, artist and album**, as the service names them.
- **Cover art**: Shazam's own, or the one AudD finds on Apple Music or Spotify. ACRCloud has none, AudD none for
  a song on neither, and Shazam may return none. The provider then looks the song up in the user's own music
  providers once per song (`get_track_by_name`), and shows that track's cover and links to it.
- **Elapsed time**: where the sample ended in the song, plus the time the request took. Shazam and AudD report where
  the sample starts in the song, so 10 seconds are added. ACRCloud reports where it ends. AudD at times reports a
  moment later in the sample instead; the elapsed time is then up to 10 seconds ahead, and the check after the
  song's expected end can come that much early and find the same song once more.
- **Duration**: ACRCloud's, or the one AudD finds on Apple Music or Spotify. Shazam gives none.

A song recognised again is reported again, which corrects the elapsed time, but isn't looked up again. The provider
can't clear what it showed: when a side ends, the song stays until the next one is recognised or the source stops
(the Sendspin source stops after its silence timeout).

## Rate limits and errors

| What happens | What the provider does |
| --- | --- |
| HTTP 429, or ACRCloud's 3015 (requests per second) | Holds every source back for the wait the service asked for, or 5 minutes. |
| ACRCloud's 3003 (quota used up) or AudD's 902 (the account's requests used up) | Holds every source back for an hour. |
| ACRCloud's 3001 or 3014 (key or signature refused), or AudD's 900, 901 or 903 (API token refused) | Logs an error and stops recognising, for all sources, until the settings change. |
| Network errors, server errors, an answer that isn't JSON, any other error a service reports | Tries that source again a minute later. |
| Anything else that goes wrong in an attempt | Logs a warning with the traceback, and tries that source again a minute later. |

No request is retried: by the time a retry could go out, its sample is stale.

## What it sends where

- To the chosen service only: 10 seconds of the source's audio, mono at 16 kHz. For Shazam it's a fingerprint
  computed from the audio, not the audio itself; ACRCloud and AudD get the audio. A request to Shazam or ACRCloud has
  the time and, for Shazam, the server's time zone. ACRCloud and AudD also get the key or token you entered, which is
  how they know the request is yours. No location or other data goes with it.
- With ACRCloud, and with Shazam or AudD for a song they have no cover for, the title, artist and album of a
  recognised song go to a search of the user's own music providers, as a search in Music Assistant would.
- Nothing is written to disk.

## Why it's built this way

- **An audio analysis provider, not a plugin.** Music Assistant already hands live-source audio to analysis
  providers and shows what they report on the source's players. A plugin would have to capture or relay the audio
  itself.
- **`shazamio-core`, not `shazamio`.** The fingerprint is the hard part, and `shazamio-core` (the Rust extension
  `shazamio` uses) computes it without any dependencies. The request itself is a few lines, sent on the server's own
  HTTP session with a short timeout. `shazamio` would bring pydantic and its own retrying HTTP client, with up to 20
  retries.
- **Counting audio seconds.** The audio is what's being recognised, so the schedule follows it.
- **No confirmation of a new song.** Fingerprint matches are rarely wrong, and waiting for a second match would leave
  the last song showing a minute into the next one. The skew filter `shazamio` offers isn't used either, as it rejects
  a record played even slightly off speed.
