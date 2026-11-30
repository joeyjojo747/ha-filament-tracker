# Fixtures

Captured from the live Home Assistant on 2026-11-30 with `scripts/capture_fixtures.py`
(read-only `GET /api/states/...`). Files with a `_source` key were rebuilt from Home Assistant's
recorder history (read through HA-MCP, read-only) for the `skimmer_lid_v7` print on 2026-11-29.

## Entity ids

Entity ids are built from the printer serial `01p00a450601013`, not from the device
name `P1S_R2D2`. Only `sensor.p1s_r2d2_ams_1_status` uses the device name.

| Role | Entity id | Fixture |
| --- | --- | --- |
| AMS tray 1 (`ams1_tray1`) | `sensor.p1s_01p00a450601013_ams_1_tray_1` | `tray_bambu.json` (Bambu PETG Basic, black) |
| AMS tray 2 (`ams1_tray2`) | `sensor.p1s_01p00a450601013_ams_1_tray_2` | `tray_bambu_2.json` (Bambu PLA Basic, blue) |
| AMS tray 3 (`ams1_tray3`) | `sensor.p1s_01p00a450601013_ams_1_tray_3` | `tray_third_party.json` (Siddament PETG, red) |
| AMS tray 4 (`ams1_tray4`) | `sensor.p1s_01p00a450601013_ams_1_tray_4` | `tray_third_party_2.json` (Siddament PETG, white) |
| External spool (`external`) | `sensor.p1s_01p00a450601013_externalspool_external_spool` | `external_spool.json` |
| External spool active | `binary_sensor.p1s_01p00a450601013_externalspool_active` | `external_spool_active.json` |
| Print status | `sensor.p1s_01p00a450601013_print_status` | `print_status.json` |
| Print progress | `sensor.p1s_01p00a450601013_print_progress` | `print_progress.json` |
| Print weight | `sensor.p1s_01p00a450601013_print_weight` | `print_weight_single.json` (no split), `print_weight_split_tray4.json`, `print_weight_split_external.json` |
| Task name | `sensor.p1s_01p00a450601013_task_name` | `task_name.json` (idle), `task_name_printing.json` |
| Active tray | `sensor.p1s_01p00a450601013_active_tray` | `active_tray.json` |

## Real 4-colour capture (2026-11-30, `4-At-Once-Filament-Swatch`)

No fixtures are hand-written any more. `print_weight_multi.json` is the real state from
Home Assistant history for a 4-colour print sent from Bambu Studio (cloud):

- Status `prepare` at 18:06:52: `Print weight` went to `0` with **no split**.
- Status `running` at 18:07:06: `Print weight` 6.9 with `AMS 1 Tray 1` 1.42, `Tray 2` 2.07,
  `Tray 3` 1.82, `Tray 4` 1.59 (sum 6.90). So the split arrives at `running`, not `prepare`,
  and multi-tray prints get one key per tray.
- `Task name`'s `ams_mapping` was `[{"ams":0,"tray":0}, ... {"ams":0,"tray":3}]` (0-based).

`tray_empty.json` is now real (from history), replacing the hand-written one.

Also seen: the AMS is an AMS 2 Pro, and `MQTT connection mode` is `bambu_cloud`.

## What the live data says (differences from the plan)

- **Tray attributes** are lower-case snake_case: `type` (material), `color`, `name`,
  `empty`, `active`, `tag_uid`, `tray_uuid`. State is the filament name.
- **Colour** is 8-digit RGBA, e.g. `#000000FF`. Parsers drop the alpha and store `#RRGGBB`.
- **Spool identity:** there are two ids. `tag_uid` is the RFID chip's id; a Bambu spool has
  a chip on each side, so it differs by which side faces the reader. `tray_uuid` is the
  spool's serial and is the same for both chips. The tracker uses `tray_uuid`.
  An untagged spool reports all zeros for both.
- **AMS trays have an `active` attribute** too (the plan assumed only the external spool did).
- **External spool** has `empty` and `active` attributes, and a separate
  `binary_sensor ..._externalspool_active`. Whether `empty` ever changes on its own is still open.
- **Print status options** reported by the sensor: `failed, finish, idle, init, offline, pause,
  prepare, running, slicing, unknown`. `finish` and `failed` match the plan.
- **Print weight** after `skimmer_lid_v7` (263.67 g) has **no per-tray attributes**, and
  `Task name`'s `ams_mapping` is `[]` after the print. See `print_weight_single.json`.
  That print was single-tray, sent from Bambu Studio, and the spool **ran out mid-print** and
  was replaced by hand. So this is a real "total only" single-tray shape, but it does not show
  whether the split appears for multi-tray prints. Not yet confirmed.

## Confirmed from Home Assistant history (2026-11-29, `skimmer_lid_v7`)

- **The per-tray split exists but is fleeting.** `Print weight` gets `"AMS 1 Tray 4": 263.67`
  when the print starts (12:08:13, status went `prepare` at 12:07:39) and the integration
  re-publishes the state *without* it about 6 s later. Reading the sensor at the end of a print
  therefore usually shows no split. **Change:** the tracker now remembers the first split seen
  while a print is open (`prints.split_json`) and uses it at the end. A later split that differs
  (17:08, `"External Spool": 263.67`, when tray 4 ran out) keeps the first one and flags the print
  for review, as the spec asks for AMS switching.
- **`External Spool` is a split key.** The parser maps it to slot `external`.
- **Every 2 hours (even hours, on the hour) all printer entities go `unavailable` for ~6 s** and
  come back. The split briefly reappears after each reconnect. Unavailable is ignored everywhere.
- **`ams_mapping`** is `[{"ams": 0, "tray": 3}]` at print start (0-based) and `[]` after the next
  reconnect. Not used: the split carries the same information.
- **A real empty tray** has state `Empty`, `empty: true`, `type: "Empty"`, `tag_uid` and
  `tray_uuid` empty strings, `color: "#00000000"`.
- **Run-out sequence:** tray 4 went `Empty` at 17:08:03 while `running`; status went `pause` at
  17:17; the owner reloaded (tray flapped loaded/empty five times 17:56-17:59 while feeding);
  `running` again at 17:59:20. The external spool's `active` flag was on from 17:08 to 17:17.
- **Status values seen:** `prepare`, `running`, `pause`, `finish`, plus `unavailable`.
