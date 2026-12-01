# Changelog

## 0.4.0

- NFC tags on spools: link a sticker to a spool from its new spool page, then tap the
  sticker with the Home Assistant phone app to put the spool in the tray that is waiting
  for it. With several trays waiting it asks which one; with none it opens the spool.
- Each spool has its own page (from the Spools page), which also offers the waiting trays.
- The database now records its schema version.

## 0.3.0

- The Trays page opens with a picture of the AMS: Trays 1 to 4 left to right as on the
  real unit, the external spool beside it. Each spool shows in its colour with a ring
  for how full it is, and the grams left. Tap a spool to change it.
- New option `ams_model` (`ams` or `ams_2_pro`) picks which AMS is drawn.

## 0.2.0

- New spool is a button that opens the form in a pop-up, instead of sitting above the list.
- Brand and material are dropdowns of the ones you have used, with "+ Add new…" for a new one.
  Typing an existing one in different capitals (ESUN) reuses its spelling (eSun).
- Spools page: switch between cards and a compact table, filter by brand, material and
  tray or storage, and sort by grams left, age, brand or material. Your choices are remembered.

## 0.1.1

- A Bambu spool seen for the first time starts at the AMS's estimate of what is left
  (e.g. 95% of a 1000 g spool = 950 g) instead of a full 1000 g. Only when it is first
  added: after that, prints and your re-weighs set its weight. Untagged spools still start
  at their labelled weight.

## 0.1.0

- First release: tracks grams left on every spool in the AMS and the external holder, any brand.
- Bambu spools recognised by their tag; any other spool asked about by phone notification.
- Each print's grams come off the spool it used; failed prints deduct by progress.
- Trays, Spools and History pages in the sidebar; every spool and tray as a sensor (MQTT).
