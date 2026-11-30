# Filament Tracker

A local Home Assistant app that tracks remaining grams on every 3D-printer filament spool, of any brand, for a Bambu Lab P1S with one AMS. It reads the existing Bambu Lab integration's entities and deducts per-tray usage when a print ends.

## Read these first

1. `docs/superpowers/specs/2026-11-30-filament-tracker-design.md` is the approved design. It says what the app must do and why.
2. `docs/superpowers/plans/2026-11-30-filament-tracker.md` is the implementation plan: eight tasks, tests first, with exact interfaces.
3. `docs/capturing-fixtures.md` explains the one thing only the owner can supply before coding starts.

The design is approved. Do not reopen its decisions. If the plan and the live system disagree (an attribute has a different name, a status has a different value), the live system wins: fix the code and the fixture notes, and tell the owner what changed.

## Rules that are never broken

- The app only reads printer state. Never call a service on the Bambu Lab integration. Never talk to the printer.
- Never guess which spool a print used. Usage that cannot be placed is stored as `held` and asked about.
- Each print is counted once, across restarts of the app or of Home Assistant.
- Remaining weight never goes below 0 g.
- Slot names are exactly `ams1_tray1`, `ams1_tray2`, `ams1_tray3`, `ams1_tray4`, `external`.
- Out of scope for this version: cost tracking, a filament catalogue, QR labels, multiple printers, Bambu Studio import, built-in low-filament alerts. Do not add them.

## How to work

- Follow the plan task by task, in order. Each task: write the failing tests, see them fail, implement, see them pass, commit.
- One commit per task, using the commit message the task gives.
- The app lives in `filament_tracker/` (a Home Assistant app repository: `repository.yaml` at the root, CI in `.github/workflows/build.yaml` publishes the image; bump `version` in `filament_tracker/config.yaml` to release). Tests stay in `tests/` at the root.
- Keep the core pure. `filament_tracker/app/bambu.py`, `db.py` and `tracker.py` take plain values and a `Store`; they import nothing from `ha.py`, `web.py` or `publish.py`. All behaviour is tested there without Home Assistant.
- Parser code is written against the captured fixtures in `tests/fixtures/`, never against assumed attribute names.
- Stop and ask the owner at these points, and nowhere else unless blocked:
  - Task 1 Step 1: the fixtures must exist before any parser code.
  - Task 7: confirm an MQTT broker is running in Home Assistant. If not, propose the fallback in the design before building it.
  - Task 8 Steps 2 to 4: installing on Home Assistant and the acceptance checklist on the real printer.
- Before saying a task is done, run the full test suite and report the actual result.

## Commands

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r filament_tracker/requirements.txt -r requirements-dev.txt
pytest -v                      # everything
pytest tests/test_tracker_prints.py -v
python -m app.main             # only works inside Home Assistant (needs SUPERVISOR_TOKEN)
```

`filament_tracker/requirements.txt`: fastapi, uvicorn, jinja2, python-multipart, aiohttp, aiomqtt.
`requirements-dev.txt`: pytest, pytest-asyncio, httpx.

## The owner's setup

- Printer device `P1S_R2D2`, AMS device `P1S_R2D2_AMS_1` (Tray 1 to Tray 4), `P1S_R2D2_ExternalSpool`, all from the Bambu Lab integration (ha-bambulab, installed through HACS).
- Home Assistant runs apps already (ESPHome Builder, File editor), and the owner uses the Home Assistant phone app.
- Exact entity ids are recorded in `tests/fixtures/README.md` once captured. Use those, not guesses built from the device names.

## Home Assistant specifics

- Home Assistant renamed "add-ons" to "apps" in 2026. Older documentation and the developer docs may still say add-on. They are the same thing. Check the current developer documentation for the manifest format before writing `config.yaml`, since details may have changed.
- Inside the container: the token is the `SUPERVISOR_TOKEN` environment variable; the websocket is `ws://supervisor/core/websocket`; REST is `http://supervisor/core/api`; MQTT broker details come from `http://supervisor/services/mqtt`; options are in `/data/options.json`; persistent files go in `/data`.
- Pages are served through ingress under a path prefix. Every link and form action must be relative.
- Pages are used mostly on a phone at the printer. Single column, large tap targets.

## Secrets

If a Home Assistant URL and long-lived token are used to capture fixtures, they live in `.env`, which is gitignored. Never print the token, never commit it, and only use it for read-only `GET /api/states/...` calls.
