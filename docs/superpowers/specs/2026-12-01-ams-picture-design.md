# AMS picture on the Trays page — design

## Why
At the printer, the owner wants to match the screen to the real AMS at a glance and see how full each spool is.

## What
- An inline SVG drawing at the top of the Trays page: a front view of the AMS with Trays 1–4 left to right, as on the real unit, and the external spool drawn beside it.
- Each loaded spool is a disc in its colour (assigned spool's colour, else the AMS-reported colour). A ring around it shows fill = `remaining_g / start_g`, limited to 0–100 %. Below it: the label (T1…T4, Ext) and grams left, or "empty" / "?" (unassigned).
- Tapping a spool opens that slot's Pick page (relative link, so it works through ingress).
- The existing tray cards stay below, unchanged.

## Config
New app option `ams_model`: `ams` (default) or `ams_2_pro`. Both have 4 trays; the option only changes the outline drawn. An unknown or missing value falls back to `ams`.

## Approaches considered
- **A. Drawing above the cards (picked).** Matches the real unit and keeps everything the page does today.
- B. Drawing replaces the cards: text and tap targets get too small on a phone.
- C. Plain coloured boxes: quicker to build, but looks less like the real unit.

## Non-goals
AMS HT / AMS Lite (they don't fit the fixed four-tray slots), Bambu product photos (copyrighted), more than one AMS, and any new reads from the printer.

## Builder's calls
- The drawing is our own SVG, built from the data the page already loads.
- Fill-level maths lives in a small pure helper in `web.py` and is unit-tested.
- Releasing this means bumping the version to 0.3.0 and adding a CHANGELOG entry.
