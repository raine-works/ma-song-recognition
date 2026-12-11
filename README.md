<p align="center"><img src="assets/logo.png" alt="Song Recognition" width="128" /></p>

# Song Recognition for Music Assistant

A [Music Assistant](https://music-assistant.io) community provider that names the song playing on a live input with
no metadata of its own, such as a turntable, and shows its **title, artist, album and cover art** on every player that
plays the input. From [raine-works](https://github.com/raine-works).

Every so often it sends a 10-second sample of the input to **Shazam** (free, no account), your own **ACRCloud**
project or your own **AudD** account, and shows the song they name. It pairs with the
[ESP32-A1S Sendspin source](https://github.com/raine-works/sendspin-a1s-source), which streams a turntable into Music
Assistant.

[![Music Assistant](https://img.shields.io/badge/Music_Assistant-Community_Provider-F2A900.svg?style=for-the-badge)](https://github.com/music-assistant/community-catalog)
[![License](https://img.shields.io/badge/License-Apache%202.0-lightgrey.svg?style=for-the-badge)](LICENSE)

[![CI](https://github.com/raine-works/ma-song-recognition/actions/workflows/ci.yml/badge.svg)](https://github.com/raine-works/ma-song-recognition/actions/workflows/ci.yml)

<a href="https://buymeacoffee.com/raineworks"><img src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black" alt="Buy Me a Coffee" /></a>

> This project is not affiliated with, authorized, or endorsed by the Music Assistant project, the Open Home
> Foundation, Shazam, Apple, ACRCloud or AudD. Shazam is used through the unofficial API of its app, which can change
> or stop at any time and may be against Shazam's terms: whether you use it is your decision. Their names are used
> here to say what the provider works with.

## Features

- **Names what's playing** on a turntable, a line-in or any other live input that allows audio analysis, about 10
  seconds into each song.
- **Title, artist, album, cover art and elapsed time** on every Music Assistant player of the input.
- **Follows the record:** checks again just after a song should end, and 10 seconds into the next track after the gap
  between them.
- **Shazam, ACRCloud or AudD:** Shazam needs nothing; ACRCloud and AudD are official services, used with a project or
  an account of your own.
- **Private by design:** only a 10-second sample goes out (for Shazam, only its fingerprint), only to the service you
  chose, and nothing is stored. A source with metadata of its own is never touched.
- **A good client:** one request every 10 seconds at most, and it waits whenever a service asks it to.

## Installation

1. As a Music Assistant administrator, enable the community catalog in the Marketplace and install
   **Song Recognition** from it.
2. Add the provider. Shazam needs nothing more; for ACRCloud, enter your project's host, access key and access
   secret; for AudD, your account's API token.
3. Play your turntable's source. About 10 seconds into a song, its title shows on the player.

Details, and which sources it follows: [docs/setup.md](docs/setup.md).

## Documentation

| Guide | |
| :--- | :--- |
| [Setup](docs/setup.md) | Installing, choosing Shazam, ACRCloud or AudD, which sources it follows |
| [How it works](docs/how-it-works.md) | When it sends a sample, what it shows, what it sends where, and why |
| [Troubleshooting](docs/troubleshooting.md) | Nothing shows, the wrong song shows, rate limits, refused credentials |
| [Development](docs/development.md) | Running, testing and releasing |

## ☕ Support

If you find this project helpful, consider buying me a coffee to support continued
maintenance and development:

<a href="https://buymeacoffee.com/raineworks"><img src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black" alt="Buy Me a Coffee" /></a>

## License

[Apache 2.0](LICENSE), like Music Assistant.
