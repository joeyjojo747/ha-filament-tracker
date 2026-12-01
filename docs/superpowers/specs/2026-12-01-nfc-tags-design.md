# NFC tags on spools — design

## Why
When a spool without a Bambu RFID tag is loaded, the app asks which spool it is and the owner picks it from a list on the phone. A tap of the phone on the spool is faster and can't pick the wrong row.

## What
- **Tags.** Cheap NFC stickers (NTAG213/215) on non-Bambu spools, written with the Home Assistant phone app (Settings → Companion app → Tags). When the phone reads one, Home Assistant fires a `tag_scanned` event with the tag's id. The AMS does not read these stickers (it only reads Bambu's own encrypted tags) and is not affected by them.
- **Linking.** Each spool's page gets a "Link NFC tag" button. After it is pressed, the next scan within 60 seconds is linked to that spool. A tag belongs to at most one spool; scanning a tag that is already on another spool during linking doesn't move it, and the notification says to unlink it there first (built this way instead of a confirm step, since the scan arrives on the phone, not the page). An "Unlink" button removes it. An archived spool keeps its tag, so a tap on it still says which spool it was.
- **Scan while a tray is waiting.** A tray is waiting when it is loaded, has no spool assigned, and the app has asked about it.
  - Exactly one tray is waiting: the scanned spool is assigned to it, exactly as if it had been picked from the list, including applying held usage. The app sends a short notification confirming "Tray 3: Siddament PETG Black".
  - More than one tray is waiting: nothing is assigned. A notification opens that spool's page, which asks which of the waiting trays it went into. The app never guesses.
- **Scan with no tray waiting.** A notification opens that spool's page, for re-weighing or checking what's left.
- **Unknown tag.** A notification opens the Spools page with the message "Tag not linked to a spool yet".
- **External spool.** It never "waits", since the app never auto-clears it. A scan doesn't assign it; use the page.

## Rules kept
- The only new input is the `tag_scanned` event from Home Assistant, which is not the printer. The app still never calls a Bambu service or talks to the printer.
- No spool is placed without the owner identifying it: a scan is the owner identifying it, and an ambiguous scan asks.
- Bambu spools are unchanged: the AMS identifies them by serial.

## Approaches considered
- **A. Home Assistant tag events (picked).** Uses the phone app the owner already has, with no new hardware and no extra permissions.
- B. URL written on the tag, opening the spool's page directly. It needs no code, but ingress URLs don't open well from a tag (a browser login instead of the HA app), and it can't assign a tray.
- C. NFC reader at the printer (ESPHome + PN532). It works without the phone, but adds hardware, and there is still the question of which tray the spool went into.

## Non-goals
Writing tags from the app, reading or writing Bambu RFID tags, QR labels, and anything to do with the AMS reading third-party tags.

## Builder's calls
- Store: a nullable unique `nfc_tag` column on `spools`, added by a schema migration (this also settles review minor M8: add `user_version`).
- Core: a pure `on_tag(store, tag_id, linking_spool_id)` in `tracker.py` returning actions (`assign`, `open_spool`, `open_spools`). Tested without Home Assistant.
- Shell: `ha.py` gets a second subscription, to `tag_scanned` events.
- Release: bump the minor version and add a CHANGELOG entry.

## Open question for the owner
None blocking. The 60-second link window and the confirm notification text can be tuned after first use.
