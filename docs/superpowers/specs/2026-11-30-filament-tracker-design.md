# Filament Tracker for Home Assistant: Design

Approved 30 Nov 2026.

## Intent

One Home Assistant app that knows how much filament is left on every spool, of any brand, and keeps that figure current as the P1S prints.

Today spools are tracked in Bambu Studio's filament manager. It only tracks Bambu spools, because it relies on the RFID tag those spools carry. Third-party spools go untracked, so there is no reliable answer to "is there enough left on this spool for this print?"

The app closes that gap. It is built rather than installed because the off-the-shelf route (Spoolman plus SpoolmanSync) means running two separate systems and depending on a young sync project. A single app inside Home Assistant is one thing to run and can be shaped to how filament is actually loaded and used here.

## Goals, non-goals and anti-goals

**Goals**

- Track remaining weight on every spool, Bambu or not.
- Deduct usage automatically when a print ends, split correctly across trays on multi-colour prints.
- Make telling the app which spool is in which tray quick, from a phone, at the printer.
- Publish each spool's remaining weight to Home Assistant so alerts and dashboards can use it.

**Non-goals for the first version**

- Cost tracking, purchase history or reorder lists.
- A shared catalogue of manufacturers and filaments. Spools are typed in by hand.
- QR-code labels and scanning.
- More than one printer. The data model should not rule it out, but nothing is built for it.
- Importing existing data from Bambu Studio.

**Anti-goals**

- Silent wrong numbers. If the app cannot tell which spool a print used, it asks. It never guesses and deducts from the wrong spool.
- A second system to run. Everything lives in the one app, with no Spoolman behind it.
- Changing anything on the printer. The app only reads printer state. It never sends commands to the P1S.

## Constraints

The app reads everything it needs from the Bambu Lab integration already installed in Home Assistant. It does not talk to the printer directly.

**What is installed**

- Printer `P1S_R2D2`, one AMS (`P1S_R2D2_AMS_1`, trays 1 to 4) and `P1S_R2D2_ExternalSpool`, all from the Bambu Lab integration.
- Home Assistant supports apps. ESPHome Builder and File editor are already running as apps.
- The Home Assistant phone app is in use, so phone notifications are available.

**What the integration provides** ([entity reference](https://docs.page/greghesp/ha-bambulab/entities))

| Need | Where it comes from |
| --- | --- |
| Is a tray loaded or empty | `Empty` attribute on each tray sensor |
| What the printer thinks is in a tray | `Type`, `Color`, `Name` attributes on each tray sensor |
| Identity of a Bambu spool | `Spool serial number` attribute on each tray sensor |
| Grams used by a print, per tray | Attributes on the `Print weight` sensor, which split the total per AMS tray |
| Which tray each slicer filament maps to | `ams_mapping` attribute on `Task name` |
| Print started, finished, failed | `Print status` sensor |
| How far a stopped print got | `Print progress` sensor |

**Limits that shape the design**

- A non-Bambu spool has no tag. The printer can report that a tray was emptied and refilled, but not which spool went in. A person has to say.
- The printer cannot tell a spool taken out and put back from a different spool of the same type and colour.
- The per-tray split depends on a mapping the printer sends only when a print starts. If Home Assistant was offline at that moment, only the total is reported.
- The reference page does not name the per-tray attributes on `Print weight`. Their exact names must be read from the live sensor.
- The external spool has no tray of its own to sense. Treat it as not detectable until proven otherwise.

## Approaches

Option C was picked: one self-contained Home Assistant app.

| Option | What it is | Trade-off |
| --- | --- | --- |
| A. Install, don't build | Spoolman plus SpoolmanSync, both off the shelf | Working straight away with no code. Two systems to run, and reliance on a young sync project with reported tray-change problems. |
| B. Build the tracker only | A small app that reads the Bambu entities and writes usage into Spoolman | Least to build. Spoolman still has to be run, and spools are managed in its separate screen. |
| C. One self-contained app (picked) | A single app with its own spool list, tray assignment and automatic deduction | Most to build. One thing to run, all inside Home Assistant, shaped to this setup. |

C was chosen over B because B keeps the two-system setup that building was meant to avoid. It was chosen over A because A solves the problem only as well as someone else's project does.

## How it behaves

The app keeps a list of spools, knows which spool sits in each tray, and takes grams off the right spool when a print ends.

### Spool list

Each spool records brand, material, colour, starting weight, remaining weight and, for Bambu spools, the tag serial number. A spool is either in a tray, in storage, or archived once empty.

- A new full spool starts at its labelled weight, 1000 g by default.
- A part-used spool starts from a weighing: weight on the scale minus the empty reel.
- Remaining weight can be corrected at any time, by typing a figure or by re-weighing.

### Tray assignment

Each of the four AMS trays and the external spool points at one spool, or at nothing. The Trays screen is the app's home page and the page a notification opens.

```
Trays                                  P1S_R2D2
------------------------------------------------
Tray 1  [#] eSun PLA+ Black        612 g  Change
Tray 2  [#] Bambu PLA Basic White  240 g  (tag)
Tray 3  [ ] empty
Tray 4  [#] PETG, grey  UNASSIGNED        Pick spool
Ext     [ ] nothing assigned              Pick spool
------------------------------------------------
1 print waiting for a spool: bracket_v3, 42 g on Tray 4
```

### Loading and unloading

The AMS reports when a tray becomes empty and when it is filled again. That is how the app knows a non-Bambu spool has been unloaded.

| What the printer reports | What the app does |
| --- | --- |
| Tray becomes empty, no print running | Clears the tray's assignment and moves the spool to storage. No notification. |
| Tray filled, tag serial present | Assigns the matching Bambu spool. If the serial is new, creates the spool from the printer's type and colour. No notification. |
| Tray filled, no tag | Sends a phone notification: "Tray 2 loaded. Which spool?" It opens a pick list with the spool last in that tray first, then spools matching the printer's type and colour, then "New spool". |
| Tray becomes empty during a print | After the print, asks "Did the spool in Tray 2 run out?" Yes sets it to 0 g and archives it. The print is flagged for review, since the AMS may have switched to a backup tray part-way. |
| Trays differ from last known state when the app starts | Treats each differing tray as unloaded then loaded, and asks as above. |

A notification that goes unanswered leaves the tray unassigned. Nothing is guessed.

The external spool is assigned by hand on the Trays screen and stays assigned until changed.

### Deduction

When a print ends, each tray's grams come off the spool assigned to that tray, and one usage record is written per spool with the print's name, date and grams.

- **Finished print:** uses the per-tray grams from the `Print weight` sensor.
- **Failed or cancelled print:** uses the per-tray grams multiplied by progress at the moment it stopped. The record is marked as an estimate and can be edited.
- **No per-tray split available:** the print is held as "needs split" and a notification asks for the grams per tray. Single-tray prints are not affected, since the total is the answer.
- **Tray had no spool assigned:** the usage is held against the tray. When a spool is next assigned to it, the app offers to apply the waiting grams to that spool.
- **Each print is counted once.** A restart of the app or of Home Assistant mid-print must not deduct twice or lose the print.

### Sensors in Home Assistant

Every spool that is not archived appears as a sensor holding its remaining grams, with brand, material, colour and current tray as attributes. Each tray also gets a sensor showing the remaining grams of whatever is loaded in it. Low-filament alerts are then ordinary Home Assistant automations and are not built into the app.

### Screens

- **Trays:** the home page shown above.
- **Spools:** the full list with add, edit, re-weigh and archive.
- **History:** usage records per print, with held and estimated records at the top for review.

## Decisions so far

Three decisions are the owner's. The rest are Claude's proposals and are open to change.

| Decision | Whose call |
| --- | --- |
| Track every spool of any brand, with usage deducted automatically | Owner |
| Build one self-contained Home Assistant app (option C) | Owner |
| On loading an untagged spool, send a phone notification that opens a pick list | Owner |
| Read printer state from the existing Bambu Lab integration, never from the printer directly | Claude |
| Bambu spools assign themselves by tag serial number | Claude |
| Part-used spools start from a weighing, minus the empty reel | Claude |
| Unloading clears the assignment silently, and the same spool is offered first on the next load | Claude |
| A tray emptying mid-print prompts "did it run out?" and flags the print for review | Claude |
| Failed and cancelled prints deduct by progress and are marked as estimates | Claude |
| Usage the app cannot place is held and asked about, never guessed | Claude |
| One sensor per spool and per tray, with alerts left to ordinary automations | Claude |
| The first-version non-goals listed above | Claude |
| Built as a local app: Python service, SQLite database in the app's data folder, web pages shown in the Home Assistant sidebar | Claude |

## Left to the builder

These are open for whoever builds it to settle, without changing what the app does.

- **Confirm the live attribute names.** Read the real `Print weight`, tray, `Task name` and `Print status` entities from Developer tools before writing any parsing code. The per-tray weight attribute names are not documented.
- **Confirm the installed integration version reports the per-tray split.** If it does not, updating the integration is a prerequisite.
- **How sensors are published.** MQTT discovery is preferred if a broker is running, since those sensors survive restarts. Otherwise, write states through the Home Assistant API and republish on start.
- **Which phone gets notifications.** Make the notify service an app setting.
- **How the app listens.** A subscription to state changes through the Home Assistant API the app is given is expected, not polling.
- **AMS backup switching.** Work out from real data whether a mid-print switch to a backup tray shows up in the per-tray figures. Until proven, keep the flag-for-review behaviour.
- **External spool.** Check whether its `Empty` attribute ever changes on its own. If it does, it can use the same load and unload handling as a tray.
- **Database layout, page framework and styling.** Pages must work well on a phone screen first.
- **Testing.** Record real sequences of entity changes for a single-colour print, a multi-colour print, a cancelled print and a spool swap, and replay them against the deduction logic.
- **Packaging.** A local app folder on this Home Assistant is enough. A public repository is not needed.
