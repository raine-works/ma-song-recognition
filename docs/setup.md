# Setup

## Install

Song Recognition is a community provider. As a Music Assistant administrator, enable the community catalog in the
Marketplace, install **Song Recognition** from it, and add the provider. The server installs its one requirement,
`shazamio-core` (the fingerprinting that Shazam needs), with it.

## Choose a service

| Setting | What it does |
| --- | --- |
| **Recognition service** | Where the samples go: **Shazam** (the default), **ACRCloud** or **AudD**. |
| **ACRCloud host** | The host of your ACRCloud project, such as `identify-eu-west-1.acrcloud.com`. A full URL works too. |
| **ACRCloud access key** | The access key of the project. |
| **ACRCloud access secret** | The access secret of the project, stored encrypted. |
| **AudD API token** | The API token of your AudD account, stored encrypted. |

The ACRCloud settings show only when ACRCloud is chosen, and the AudD one only when AudD is.

### Shazam

Needs nothing. Shazam has no public API: the provider talks to the API Shazam's own app uses, as the open source
[shazamio](https://github.com/shazamio/ShazamIO) library does. It's free and recognises the most music, but Shazam can
change or limit it at any time, and using it may be against Shazam's terms. Whether you use it is your decision.

### ACRCloud

An official service with a free trial and paid plans.

1. Create an account at [ACRCloud](https://www.acrcloud.com) and, in its console, an audio recognition project
   that uses ACRCloud's music database.
2. Copy the project's host, access key and access secret into the provider's settings.

With ACRCloud chosen and any of the three missing, the provider doesn't start: its entry in the settings says what's
missing. A key or secret ACRCloud refuses turns recognition off until the settings change; the log says so.

ACRCloud returns no cover art, so for its matches the provider looks the song up in your own music providers (the
ones you've added to Music Assistant) and shows the cover and a link to the track when it finds one.

### AudD

An official service with a free trial and paid plans.

1. Create an account at [AudD](https://audd.io) and copy the API token from its
   [dashboard](https://dashboard.audd.io).
2. Paste the token into the provider's settings.

With AudD chosen and no token, the provider doesn't start: its entry in the settings says what's missing. A token AudD
refuses turns recognition off until the settings change; the log says so.

AudD returns the cover art and the length of a song it finds on Apple Music or Spotify. For a song on neither, the
provider looks the cover up in your own music providers, as it does for ACRCloud, and checks the source again a minute
later, as it does with Shazam.

## Which sources it follows

The provider follows **live sources** only, never tracks, radio or podcasts. A live source is followed when its
provider allows audio analysis:

- The **Sendspin source** provider allows it for each device unless you turn it off in the device's settings, as the
  device can't say whether it's a turntable or something else. Turn it off for an input whose sound you don't want
  sent anywhere.
- The **VBAN receiver** provider allows it too, unless you turn it off in the provider's settings.
- Inputs that deliver a streaming service (AirPlay, Spotify Connect and the like) don't allow it: they bring their own
  metadata.

A source that reports metadata of its own is never overwritten: the provider stops sending its audio as soon as it
does.
