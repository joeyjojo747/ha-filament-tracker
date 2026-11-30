# Fixtures

Captured from the live Home Assistant on 2026-11-30 with `scripts/capture_fixtures.py`
(read-only `GET /api/states/...`).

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
| Print weight | `sensor.p1s_01p00a450601013_print_weight` | `print_weight_single.json` (see below) |
| Task name | `sensor.p1s_01p00a450601013_task_name` | `task_name.json` |
| Active tray | `sensor.p1s_01p00a450601013_active_tray` | `active_tray.json` |

## PROVISIONAL files: the app must not go into real use until these are real

| File | Status |
| --- | --- |
| `print_weight_multi.json` | Hand-written. Per-tray keys `AMS 1 Tray N` are assumed (the parser matches `^AMS (\d+) Tray (\d+)$`, case-insensitive). Replace after a two-colour print from Bambu Studio. |
| `tray_empty.json` | Hand-written. Assumes `empty: true` and an all-zero `tray_uuid`. Replace after pulling a spool. |

Each provisional file carries a `_provisional` key. Also still to capture: `task_name.json`
again while a print is running (to see `ams_mapping` populated).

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
