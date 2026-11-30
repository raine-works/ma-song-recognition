# Song Recognition for Music Assistant

Names the song playing on a live input that has no metadata of its own, such as a turntable, and shows its title,
artist, album and cover art on every player that plays the input.

It's a [community provider](https://github.com/music-assistant/community-catalog) for
[Music Assistant](https://music-assistant.io). Every so often it sends a 10-second sample of the input's audio to a
recognition service, and shows the song the service names:

- **Shazam** (default): free, with no account. It uses the unofficial API of Shazam's app, which can stop working
  without notice.
- **ACRCloud**: an official service, with a project of your own (it has a free trial).

It follows any live source that allows audio analysis, such as the
[ESP32-A1S Sendspin source](https://github.com/raine-works/sendspin-a1s-source) with a turntable, or another line-in.
It never stores the audio.

## Get started

1. As a Music Assistant administrator, enable the community catalog in the Marketplace and install
   **Song Recognition** from it.
2. Add the provider. Shazam needs nothing more; for ACRCloud, enter your project's host, access key and access
   secret.
3. Play your turntable's source. About 10 seconds into a song, its title shows on the player.

The [documentation](docs/README.md) covers setup, how it decides when to listen, privacy, troubleshooting and
development.

## Licence

[Apache-2.0](LICENSE).
