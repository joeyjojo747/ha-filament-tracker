# Capturing fixtures

The parsers are written against real data from your Home Assistant, because the per-tray weight attribute names are not documented. This is the first step of Task 1 and needs you.

## What is needed

Eight entity snapshots, each saved as a JSON file in `tests/fixtures/`:

| File | Entity, and the moment to capture it |
| --- | --- |
| `tray_bambu.json` | An AMS tray holding a Bambu spool |
| `tray_third_party.json` | An AMS tray holding a non-Bambu spool |
| `tray_empty.json` | An AMS tray with nothing loaded |
| `external_spool.json` | The external spool entity |
| `print_weight_single.json` | `Print weight`, straight after a single-colour print finishes |
| `print_weight_multi.json` | `Print weight`, straight after a print using two or more trays finishes |
| `task_name.json` | `Task name`, during or straight after a print |
| `print_status.json` | `Print status`, any time |

The two `print_weight` files matter most. Capture them before starting another print, since the sensor changes when the next job starts.

Each file has this shape:

```json
{
  "entity_id": "sensor.example",
  "state": "12.5",
  "attributes": { "...": "..." }
}
```

Also write the eight entity ids, plus the entity ids of all four trays and `Print progress`, into `tests/fixtures/README.md`.

## Option A: copy by hand

1. In Home Assistant open Developer tools, then States.
2. Type `p1s_r2d2` in the entity filter.
3. Click an entity. Its state and attributes appear at the top of the page.
4. Copy the entity id, the state and the attributes into a file of the shape above. The attributes are shown as YAML; paste them to Claude Code and ask it to convert them to JSON.

## Option B: let Claude Code fetch them

1. In Home Assistant open your profile, then Security, and create a long-lived access token.
2. In the project folder create a file named `.env` containing:

   ```
   HA_URL=http://homeassistant.local:8123
   HA_TOKEN=paste-the-token-here
   ```

3. Ask Claude Code to write `scripts/capture_fixtures.py`, which reads `.env` and saves `GET /api/states/<entity_id>` for each entity. It only reads; it changes nothing in Home Assistant.
4. Run it once now for the tray and status entities, and again straight after each of the two prints for the `print_weight` files.

`.env` is gitignored. Delete the token in Home Assistant once the fixtures are captured if you no longer want it.

## If you cannot do a multi-colour print yet

Capture everything else and tell Claude Code. It can build Tasks 1 to 4 with a hand-written `print_weight_multi.json` marked as provisional in `tests/fixtures/README.md`, and the parser gets corrected when the real one arrives. The app must not be installed for real use until that file is real.
