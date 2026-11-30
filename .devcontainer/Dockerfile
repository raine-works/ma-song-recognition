# the base of the official server image: Python, ffmpeg and the system libraries the server needs
FROM ghcr.io/music-assistant/base:1.7.1@sha256:61bd84d1ab0f2ee7c0b3edb57b2d66639c07a98077803ad815b2100fa55e02dc

# git for the server installed from its source; the compilers for a server requirement that is
# built from source
RUN apt-get update \
    && apt-get install -y --no-install-recommends git gcc g++ \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 /uv /uvx /bin/
