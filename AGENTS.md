# Agent guidance for ma-song-recognition

## Raineworks base rules

This repository follows Raineworks' base rules, in [`.raineworks/base.md`](.raineworks/base.md): read them before
changing anything. They're a copy of `base.md` in `raine-works/agents`, kept current by its sync: change them there,
not here. Where this file is more specific, it wins.

@.raineworks/base.md

## This repository

A community provider for Music Assistant, an async Python server that plays music from streaming services and
libraries on the user's own speakers. `song_recognition` is an audio analysis provider: it follows live sources
without metadata (a turntable through a Sendspin source, a line-in) and shows the song a recognition service names in
a short sample of their audio. Servers install it from the community catalog. How it works and why is in
[`docs/`](docs/README.md).

| Path | What it is |
| --- | --- |
| `song_recognition/` | The provider: the folder the server and the community catalog load it from. |
| `tests/` | Its tests; `test_provider.py` boots a real server that loads the provider. |
| `docs/` | Installing, using and developing it, and its design. |
| `scripts/` | `server_pin.py` and `run.sh`, from the community provider template. |

### Never write code that

- gets around an account, a subscription tier, a region or a service's limit of streams, or gets
  around copy protection to give more than the service's own app gives the user's account
  (decoding protected audio with the user's own account to play it is fine);
- downloads, exports or archives music, or writes audio of a service to disk;
- hands a service's own audio address to anything outside the server (a media item, an API result
  or a route);
- calls a service's API without a throttler, asks again for what the cache holds, keeps sending
  while the service asks to wait, or walks its catalogue for one user action;
- sends the user's data anywhere but the service it connects to, loads code from somewhere else
  while it runs, or does something the manifest's description does not mention;
- offers AI assistants tools (`mcp_tools`) whose description or results do more than describe the
  tool and report what it did;
- mainly exists to load other providers, or third-party lists of sources;
- writes into the provider's own folder.

The [community catalog rules](https://github.com/music-assistant/.github/blob/main/COMMUNITY_CATALOG_RULES.md)
have the full text. For this provider in particular: audio goes only to the recognition service the user chose, only
as a sample of about 10 seconds, and is never kept; the manifest's description says so, and must keep saying what the
provider sends where.

### How to work here

- `uv run pytest`, `uv run ruff check .`, `uv run ruff format .`, `uv run mypy` and
  `uv run codespell` must pass.
- Never block the event loop; wrap blocking calls in `asyncio.to_thread`. `process_pcm_chunk` returns at once:
  recognition runs in a task of its own.
- Requirements in `manifest.json` are package names with version specifiers only, and come as
  wheels for the Python version and platform of the server: a package that only comes as source
  cannot be installed. Each one is also in the `dev` group of `pyproject.toml`, at the same version, so the tests run
  against it.
- `provides` in `manifest.json` is for discovery only, such as the filters of the Marketplace;
  what the provider does always comes from its code. A music provider lists the media types it
  offers whatever its config or account (`artist`, `album`, `track`, `playlist`, `radio`,
  `podcast`, `audiobook`, `sound_effect`); a plugin lists its main features (`audio_source`, `ai`,
  `tts`, `scrobble`, `assistant`, `visualizer`, `recommendations`, `fun`).
- Follow the server's code style: Sphinx docstrings with `:param:`, the summary of a multi-line
  docstring on the line after the quotes, comments only where the code is not obvious.
- Every text a user sees (settings, errors) is in `song_recognition/strings.json`; an error a user sees carries a
  `translation_key` from its `errors`.
- The server loads the provider as a module of its own (`music_assistant.providers.song_recognition`), so in tests
  that go through the server, compare its classes by name, not with `isinstance`.
- The server pin is the `music-assistant` line in `pyproject.toml`; change it only when asked,
  with `scripts/server_pin.py`.
- **A release is merging the release pull request** (`Release v<version>`, kept open by `release-pr.yml`), which sets
  `"version"` in `song_recognition/manifest.json`; `release.yaml` then publishes `v<version>` once CI passes. Never
  set the version or make a release by hand. A pull request title starting `feat:` makes a minor release, `<type>!:`
  a major one ([Development](docs/development.md#release)).
