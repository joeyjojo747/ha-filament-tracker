<img src="filament_tracker/logo.png" alt="Filament Tracker" width="250">

# Filament Tracker for Home Assistant

A Home Assistant app that keeps the grams left on every 3D-printer filament spool, of any
brand, for a Bambu Lab printer with one AMS. It reads the
[Bambu Lab integration](https://github.com/greghesp/ha-bambulab)'s entities (it never talks
to the printer) and takes each print's grams off the spool it used.

## Install

[![Add repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fjoeyjojo747%2Fha-filament-tracker)

Or: **Settings > Apps > App store > ⋮ > Repositories**, add
`https://github.com/joeyjojo747/ha-filament-tracker`, then install **Filament Tracker**.
Setup and options are in [filament_tracker/DOCS.md](filament_tracker/DOCS.md).

## Development

```bash
python -m venv .venv && .venv/Scripts/activate      # Linux/macOS: source .venv/bin/activate
pip install -r filament_tracker/requirements.txt -r requirements-dev.txt
pytest -v
```

The app lives in `filament_tracker/`; tests are in `tests/`, with fixtures captured from a
real printer (see `tests/fixtures/README.md`). Pushing to `main` runs the tests and, when
the version in `filament_tracker/config.yaml` is new, publishes the image to GHCR.
