# Installing and using

The repository still holds the provider of the community provider template it started from,
`example_music`: a music source that plays a few test tones, without an account or network. It is
not in the community catalog yet. This page describes how it is installed and used; it changes
when the song recognition provider replaces the example.

## Installing

An administrator of a Music Assistant server installs a community provider from the
[community catalog](https://github.com/music-assistant/community-catalog), once the provider has
a release that passes the catalog's checks and a registry maintainer has admitted it (see
[Development](development.md#releasing)).

To try it before that, run it from this repository in a development server, as
[Development](development.md#running) describes.

## Using

Open the server's web interface, go to Settings > Music sources, add **Example music** and play
one of its tracks in the web player. It needs no settings.
