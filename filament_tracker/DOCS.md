# Filament Tracker

A Home Assistant app that keeps the grams left on every filament spool, of any brand, for a
Bambu Lab P1S with one AMS. It reads the Bambu Lab integration's entities (never the printer)
and takes each print's grams off the spool in the tray it used.

- **Trays** (home page, also opened by notifications): what is in each AMS tray and the
  external spool, with grams left. Questions waiting for you appear here.
- **Spools:** add, edit, re-weigh and archive spools.
- **History:** every print and what it used. Prints that need a split, a review or an estimate
  are at the top.

Every spool and tray also appears in Home Assistant as a sensor (MQTT discovery), so low-filament
alerts are ordinary automations.

## Install

1. In Home Assistant open **Settings > Apps > App store**, open the three-dot menu, choose
   **Repositories** and add `https://github.com/joeyjojo747/ha-filament-tracker`.
2. Install **Filament Tracker** from the new repository's section of the store.
3. On the **Configuration** tab set `notify_service` to your phone's notify service, e.g.
   `mobile_app_my_phone` (without `notify.`). Check the entity options match your printer. Save.
4. Start the app. Turn on **Show in sidebar**.
5. Check the log shows `connected to Home Assistant`, `reconciled 5 slots` and
   `connected to MQTT broker`.

The database is `/data/filament.db` inside the app and is included in Home Assistant backups.

## Options

| Option | Default | What it is |
| --- | --- | --- |
| `ams1_tray1_entity` .. `ams1_tray4_entity` | `sensor.p1s_01p00a450601013_ams_1_tray_N` | The four AMS tray sensors |
| `external_entity` | `sensor.p1s_01p00a450601013_externalspool_external_spool` | The external spool sensor |
| `print_status_entity` | `sensor.p1s_01p00a450601013_print_status` | Print status |
| `print_progress_entity` | `sensor.p1s_01p00a450601013_print_progress` | Print progress (%) |
| `print_weight_entity` | `sensor.p1s_01p00a450601013_print_weight` | Print weight, with the per-tray split |
| `task_name_entity` | `sensor.p1s_01p00a450601013_task_name` | Task name |
| `notify_service` | none, required | Phone notify service, e.g. `mobile_app_my_phone` |
| `panel_url` | empty: the app's own sidebar page, read from the Supervisor | Page a notification opens. Only set it if tapping a notification opens the wrong page. |
| `ams_model` | `ams` | Which AMS the Trays page draws: `ams` or `ams_2_pro`. Only changes the picture. |

## How it decides

- Bambu spools are recognised by their tag serial (`tray_uuid`) and assigned silently.
  A new one starts at the AMS's estimate of what is left (`remain` % of the labelled
  weight); re-weigh it for an exact figure.
- Any other spool: a notification asks which spool went in. Unanswered means unassigned; nothing is guessed.
- A spool pulled out while idle goes to storage silently and is offered first next time.
- At the end of a print each tray's grams come off its spool. The integration shows the
  per-tray split only for a few seconds after a print starts, so the app remembers it.
  Failed or cancelled prints deduct by progress and are marked as estimates.
- Usage that cannot be placed is held and shown on the Trays page until you pick a spool.
- A spool that empties mid-print, or a split that changes mid-print, flags the print for review.
- Each print is counted once, even across restarts.

## NFC tags on spools

Spools without a Bambu RFID tag can carry a cheap NFC sticker (NTAG213 or NTAG215), so a
tap of your phone tells the app which spool you loaded instead of picking it from a list.
The AMS doesn't read these stickers and isn't affected by them.

**Once per sticker:** in the Home Assistant phone app open Settings → Companion app →
Tags, write the sticker, and stick it on the side of the spool.

**Once per spool:** open the spool (Spools → the spool → *Spool page and NFC tag*), tap
**Link NFC tag**, then tap the sticker with your phone within 60 seconds. You get a
"NFC tag linked" notification and the page shows the tag. A tag already on another spool
is not moved: unlink it there first.

**From then on:**

- Load the spool and, when the app asks which spool went in, tap the sticker. If that is
  the only tray waiting, the spool goes in it (with any grams held for that tray) and the
  question is replaced by a confirmation.
- If more than one tray is waiting, the app doesn't guess: the notification opens the
  spool's page and you pick the tray.
- With no tray waiting, the tap opens the spool's page. An unlinked tag says so.
- Taps never assign the external spool or an archived spool.

## Findings from the real printer

Left open by the design, to be filled in after acceptance:

- Does the external spool's `empty` attribute ever change on its own? _Not yet observed._
- Does an AMS backup switch show in the per-tray figures? _Partly: when tray 4 ran out on
  2026-11-29 the split switched to `External Spool` for nine minutes. Kept as flag-for-review._
