# Changelog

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
