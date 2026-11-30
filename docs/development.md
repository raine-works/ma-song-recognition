# Development

The repository was made from Music Assistant's
[community provider template](https://github.com/music-assistant/community-provider-template), and keeps its tools.

## Set up

With [uv](https://docs.astral.sh/uv/) and ffmpeg 8 or newer on macOS or Linux:

```sh
uv sync
uv run pre-commit install
```

Or open the repository in VS Code and choose **Reopen in Container**.

## Run

```sh
scripts/run.sh
```

starts a Music Assistant server in dev mode that loads the provider from this repository, with its data in `.data/`
(delete it to start over). Open <http://localhost:8095>, create the first user and add the provider. To try it with a
real source, add the Sendspin source provider and pair a device, or point a player at a line-in. Restart the server
after a change to the code.

## Test

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run codespell
```

| Tests | What they cover |
| --- | --- |
| `tests/test_audio.py` | PCM formats to mono, resampling, loudness, the WAV sample. |
| `tests/test_schedule.py` | When attempts start: the first one, gaps, known and unknown lengths, backoff, failures. |
| `tests/test_services.py` | The requests to Shazam and ACRCloud, the reading of their answers and their errors, against a fake HTTP session. |
| `tests/test_provider.py` | The provider in a real server: what it reports, rate limits, refused credentials, settings. |
| `tests/test_files.py` | The manifest, the texts and the icon, as the community catalog checks them. |

No test talks to Shazam or ACRCloud. To check a change against the real Shazam, fingerprint a few seconds of a
song with `ShazamService` from a script; keep it to a few requests, as Shazam answers a quick burst with HTTP 429.

## Server version

The server version the provider is developed against is the `music-assistant` line in `pyproject.toml`. Move it with
`uv run python scripts/server_pin.py <version>` and `uv lock`, in a pull request of its own.

## Release

A GitHub release whose tag is the version (`v1.2.0`), not a pre-release, is a release: the community catalog checks
each one and offers it to servers. The first release is submitted to the catalog once, with its
[Submit a provider](https://github.com/music-assistant/community-catalog/issues/new?template=submit-provider.yml) form.
