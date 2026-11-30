# Development

## Setting up

You need [Docker](https://www.docker.com/products/docker-desktop/) and
[VS Code](https://code.visualstudio.com/) with the Dev Containers extension, on Windows, macOS or
Linux. Open the repository in VS Code and choose **Reopen in Container**; the first build
downloads the server and takes a few minutes.

Without the container, on macOS or Linux, install [uv](https://docs.astral.sh/uv/) 0.13.8 (the
version `required-version` in `pyproject.toml` asks for, and the one in the container) and
ffmpeg 8 or newer, then run `uv sync`.

## Running

Run the task **Run Music Assistant** (Terminal > Run Task) or `scripts/run.sh`, or press F5 to run
it in the debugger. Open <http://localhost:8095>, create the first user, add the provider under
Settings > Music sources and play a track in the web player; speakers in your network usually
cannot reach a server inside the container.

When the provider is not offered there, the output of the server says why; when it fails to start,
its entry in the settings shows the error. Restart the server after a change to the code; delete
`.data/` to start over with an empty server.

## Testing

```sh
uv run pytest
uv run ruff check .
uv run ruff format .
uv run mypy
uv run codespell
```

`uv run pytest` checks the manifest, the texts, the requirements and the icon, and boots a real
server that loads the provider and asks it for a track. `pytest_plugins = ["music_assistant.testing"]`
in `tests/conftest.py` gives the fixture `mass`: a started server that loads this repository,
announces nothing on the network and listens only on the local machine. What the provider asks of
its service still goes out.

Lint, type check and spelling run on every commit once `uv run pre-commit install` has run (the
container does that). CI runs all of this, and the checks the community catalog runs on every
release. A check that fails says exactly what is wrong;
[What a provider needs](https://github.com/music-assistant/community-catalog/blob/main/MAINTAINING.md#what-a-provider-needs)
lists the exact limits.

## The server version

The server version the provider is developed against is the `music-assistant` line in
`pyproject.toml`: a release tag or a commit of the server after the `@`. To move to a release, run
`uv run python scripts/server_pin.py 2.11.0` and then `uv lock`; the script also copies the
requirements of the server's Sendspin provider, which the server starts at every boot. The
workflow **Server pin** under Actions does the same once the type check and the tests pass on the
new release.

## Releasing

A release is a GitHub release, not a pre-release, whose tag is the version, such as `v1.2.0`. The
workflow **Release note** under Actions has Claude write the release's note, for the administrators
who install the provider, and puts it on the release.

To be listed, the provider is submitted once with the form
[Submit a provider](https://github.com/music-assistant/community-catalog/issues/new?template=submit-provider.yml).
It needs a public repository with an open source licence and a release that passes the checks.
The result of the checks appears as a comment on the issue; a registry maintainer then decides once
about what the provider does. The
[registry's README](https://github.com/music-assistant/community-catalog#admission) has the details.

After admission, each new release is picked up by the registry, which looks for new releases once
a night and offers each version to the channels it passes on: nightly, beta, and one per stable
version such as stable 2.11. When a release fails, or a version stops loading on a channel, the
registry opens an issue on its own repository with the reason, and closes it by itself when a later
release passes.
[What the nightly test reports](https://developers.music-assistant.io/building-a-provider/#what-the-nightly-test-reports)
has the details.
