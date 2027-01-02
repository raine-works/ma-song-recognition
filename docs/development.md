# Development

The repository was made from Music Assistant's
[community provider template](https://github.com/music-assistant/community-provider-template), and keeps its tools.

## Set up

Open the repository in VS Code with the Dev Containers extension and choose **Reopen in Container**; the first build
downloads the server and takes a few minutes.

Without the container, on macOS or Linux, install [uv](https://docs.astral.sh/uv/) 0.13.8 (the version
`required-version` in `pyproject.toml` asks for, and the one in the container) and ffmpeg 8 or newer, then:

```sh
uv sync
uv run pre-commit install
```

## Run

```sh
scripts/run.sh
```

starts a Music Assistant server in dev mode that loads the provider from this repository, with its data in `.data/`
(delete it to start over). In VS Code, the task **Run Music Assistant** or F5 does the same. Open
<http://localhost:8095>, create the first user and add the provider. To try it with a real source, add the Sendspin
source provider and pair a device, or point a player at a line-in; speakers in your network usually can't reach a
server inside the container. When the provider fails to start, its entry in the settings shows the error. Restart the
server after a change to the code.

## Test

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run codespell
```

Lint, type check and spelling also run on every commit once `uv run pre-commit install` has run (the container does
that). CI runs all of it, and the checks the community catalog runs on every release; a check that fails says what's
wrong, and [What a provider needs](https://github.com/music-assistant/community-catalog/blob/main/MAINTAINING.md#what-a-provider-needs)
lists the exact limits.

| Tests | What they cover |
| --- | --- |
| `tests/test_audio.py` | PCM formats to mono, resampling, loudness, the WAV sample. |
| `tests/test_schedule.py` | When attempts start: the first one, gaps, known and unknown lengths, backoff, failures. |
| `tests/test_services.py` | The requests to Shazam, ACRCloud and AudD, the reading of their answers and their errors, against a fake HTTP session. |
| `tests/test_provider.py` | The provider in a real server: what it reports, rate limits, refused credentials, settings. |
| `tests/test_files.py` | The manifest, the texts and the icon, as the community catalog checks them. |

`tests/test_provider.py` uses the server's `mass` fixture (`pytest_plugins = ["music_assistant.testing"]` in
`tests/conftest.py`): a started server that loads this repository, announces nothing on the network and listens only
on the local machine. No test talks to Shazam, ACRCloud or AudD. To check a change against the real Shazam,
fingerprint a few seconds of a song with `ShazamService` from a script; keep it to a few requests, as Shazam answers a
quick burst with HTTP 429.

## Logo

`assets/logo.svg` is the logo, and `song_recognition/icon.svg` is the same drawing as the provider's icon (the
community catalog takes at most 5 KB). `assets/logo.png` (512×512, for the README and raineworks.com) is rendered from
the SVG; on macOS, `qlmanage -t -s 1024 -o <dir> assets/logo.svg` renders it, and its corners then need to be made
transparent again, as Quick Look fills them white.

## Server version

The server version the provider is developed against is the `music-assistant` line in `pyproject.toml`: a release tag
or a commit of the server after the `@`. Move it with `uv run python scripts/server_pin.py <version>` and `uv lock`,
in a pull request of its own; the script also copies the requirements of the server's Sendspin provider, which the
server starts at every boot. The workflow **Server pin** does the same for each new nightly and beta of the server
(or by hand, under Actions): once the type check and the tests pass on the new release, it opens the move as the pull
request `Develop against server <version>`, as the docs-sync app. A newer release replaces one still waiting. A move
that fails opens an issue instead, which the next move that passes closes.

`pyproject.toml` leaves orjson out of the lockfile (`exclude-dependencies`): it has known security holes and no fixed
release. The server loads [meteorjson](https://github.com/trailofbits/meteorjson), a patched fork, wherever orjson is
imported, and a test checks that it does. The fork is promised fixes until May 31, 2027; once orjson has a fixed release
that the server uses, the exclusion can go.

It also moves Pillow to 13.1.0 (`override-dependencies`), which fixes security holes in 13.0.0, the exact version the
server asks for. This changes only the environment the tests run in: a server uses the Pillow it came with. Once the
pinned server asks for 13.1.0 or newer, the override can go.

## Release

A release is a GitHub release, not a pre-release, whose tag is the version, such as `v1.2.0`, and it's made by CI,
never by hand:

1. On every push to `master`, **Release pull request** (`release-pr.yml`, Raineworks' shared workflow) keeps one pull
   request, `Release v<version>`, open with the next version written into `"version"` of
   `song_recognition/manifest.json` (Music Assistant ignores the key; it's there for the release). The version moves
   by what was merged since the last release that changed `song_recognition/` (tests aside): major for a breaking
   change (a title like `feat!: …`), minor for a `feat: …`, patch for anything else.
2. **Merging that pull request is the release.** Once CI passes on it, **Release** (`release.yaml`) publishes the
   GitHub release `v<version>` as the docs-sync app. That starts **Release note** (`release.yml`), which has Claude
   write the release's note for the administrators who install the provider and puts it on the release.

A push that doesn't change the version releases nothing.

To be listed, the provider is submitted once with the form
[Submit a provider](https://github.com/music-assistant/community-catalog/issues/new?template=submit-provider.yml): it
needs a public repository with an open source licence and a release that passes the checks. The result of the checks
appears as a comment on the issue, and a registry maintainer then decides once about what the provider does (the
[registry's README](https://github.com/music-assistant/community-catalog#admission) has the details).

After that, the registry looks for new releases once a night and offers each version to the channels it passes on:
nightly, beta, and one per stable version such as stable 2.11. When a release fails, or a version stops loading on a
channel, it opens an issue on its own repository with the reason, and closes it by itself when a later release passes
([What the nightly test reports](https://developers.music-assistant.io/building-a-provider/#what-the-nightly-test-reports)).
