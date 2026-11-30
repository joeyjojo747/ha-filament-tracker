#!/command/with-contenv bashio
# shellcheck shell=bash
bashio::log.info "Starting Filament Tracker"
cd /srv || exit 1
exec python3 -m app.main
