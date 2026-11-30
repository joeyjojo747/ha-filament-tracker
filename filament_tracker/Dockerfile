# Base image tag from the Home Assistant app docs (Oct 2026). Pure-Python dependencies with
# musl wheels for both architectures, so one stage serves amd64 and aarch64.
FROM ghcr.io/home-assistant/base-python:3.14-alpine3.24 AS runtime

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD ["/run.sh"]

# Home Assistant names architectures differently from Docker.
FROM runtime AS runtime-amd64
LABEL io.hass.arch="amd64"
FROM runtime AS runtime-arm64
LABEL io.hass.arch="aarch64"

FROM runtime-${TARGETARCH}
ARG BUILD_VERSION=dev
LABEL io.hass.type="app" \
      io.hass.version="${BUILD_VERSION}" \
      io.hass.name="Filament Tracker" \
      io.hass.description="Tracks the grams left on every filament spool in a Bambu Lab AMS, any brand" \
      io.hass.url="https://github.com/joeyjojo747/ha-filament-tracker" \
      org.opencontainers.image.source="https://github.com/joeyjojo747/ha-filament-tracker"
