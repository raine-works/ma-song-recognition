# Song Recognition for Music Assistant

A community provider for [Music Assistant](https://music-assistant.io) that is to recognise songs.
An administrator of a Music Assistant server will install it from the
[community catalog](https://github.com/music-assistant/community-catalog).

The repository is at its start: it still holds `example_music`, the music source of the community
provider template it began from, which plays a few test tones without an account or network, with
its tests, a development container and CI.

## Getting started

Open the repository in VS Code with the Dev Containers extension and choose **Reopen in Container**,
then run `scripts/run.sh` and open <http://localhost:8095>. `uv run pytest` runs the tests.

## Documentation

The [documentation](docs/README.md) covers installing and using the provider, how it works, and
development: setting up, running, testing, the server version and releasing.

## Licence

Apache-2.0, like Music Assistant.
