# How it works

A community provider is a folder the Music Assistant server loads into its own process. It is
never installed as a package: the server reads its `manifest.json`, installs the requirements
listed there next to its own packages and imports the folder.

## The parts

| Path | What it is |
| --- | --- |
| `example_music/__init__.py` | The provider: its setup, its config entries and the music provider itself. |
| `example_music/manifest.json` | Its type, domain, name, code owners and requirements ([all fields](https://github.com/music-assistant/server/blob/dev/DEVELOPMENT.md#%EF%B8%8F-manifest-file)). |
| `example_music/strings.json` | Its texts in English: the name, the description and the labels of its settings. |
| `example_music/translations/` | Its texts in other languages the server has, such as `nl.json`. |
| `example_music/icon.svg` | Its icon. |
| `tests/` | Checks of the files and a test that boots a real server with the provider loaded. |
| `scripts/run.sh` | Starts a development server that loads the provider from this repository. |
| `scripts/server_pin.py` | Moves the server version the provider is developed against. |
| `scripts/rename.py` | The template's script to rename the provider's folder and domain. |
| `.devcontainer/` | The development container: the server's base image with uv. |

`provides` in the manifest is for discovery only, such as the filters of the Marketplace; what the
provider does always comes from its code.

## The rules it keeps to

A provider runs inside the user's server, so it never blocks the event loop and never writes into
its own folder. The
[community catalog rules](https://github.com/music-assistant/.github/blob/main/COMMUNITY_CATALOG_RULES.md)
say what a provider may do: what the service's own app does for the user's account, and no more.
A provider that talks to a service is a good client of it: a throttler in front of its API, the
cache for what repeats, no new requests while the service asks to wait, and no walking of the
service's catalogue for one user action. The
[developer guide of the server](https://github.com/music-assistant/server/blob/dev/DEVELOPMENT.md)
explains the helpers that do this. `AGENTS.md` lists the same rules for this repository.
