# Filament Tracker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local Home Assistant app that tracks remaining grams on every filament spool, of any brand, by reading the existing Bambu Lab integration's entities and deducting per-tray usage when a print ends.

**Architecture:** One Python service in one container. A pure, synchronous core (`bambu.py` parsers, `db.py` store, `tracker.py` rules) holds all behaviour and is tested without Home Assistant. A thin async shell (`ha.py`, `publish.py`, `web.py`, `main.py`) feeds it entity changes from the Home Assistant websocket API, sends phone notifications, publishes sensors over MQTT discovery and serves three pages through ingress.

**Tech Stack:** Python 3.12, FastAPI + Jinja2 + uvicorn, aiohttp (HA websocket and REST), aiomqtt, SQLite (stdlib `sqlite3`), pytest. No JavaScript framework; plain HTML forms.

**Spec:** `docs/superpowers/specs/2026-11-30-filament-tracker-design.md`. Read it before starting; this plan argues from it.

## Global Constraints

- The app only reads printer state. It never calls a service on the Bambu Lab integration and never talks to the printer.
- Never guess. Usage that cannot be placed on a spool is stored as `held` and asked about.
- Each print is counted once, across restarts of the app or of Home Assistant.
- Remaining weight never goes below 0 g.
- All weights are grams, stored as `REAL`, shown rounded to whole grams.
- A new full spool defaults to 1000 g.
- Slot names are exactly `ams1_tray1`, `ams1_tray2`, `ams1_tray3`, `ams1_tray4`, `external`.
- Pages must be usable on a phone-width screen (single column at 380 px).
- Database file lives at `/data/filament.db` (the app's persistent data folder).
- Out of scope: cost tracking, filament catalogue, QR labels, multiple printers, Bambu Studio import, built-in low-filament alerts.

## Review Focus

1. **Restart mid-print.** App or HA restarts while a print runs: the print is still deducted exactly once when it ends. (Task 4)
2. **Printer switched off.** Tray entities go `unavailable` or `unknown`: this is not an unload and clears no assignment. (Task 3)
3. **No weight reported.** Print ends with total 0 g or a non-numeric state (common for prints started from the SD card): record the print as `needs_split`, deduct nothing, ask. (Task 4)
4. **Deduction larger than what is left.** Spool has 30 g, print used 42 g: remaining becomes 0, the usage record keeps 42 g, the spool is flagged `overdrawn`. (Task 4)
5. **Two trays swapped back to back.** Two load events seconds apart: one notification per slot, and assigning one slot leaves the other unassigned. Assigning a spool already in another slot moves it and empties that slot. (Task 3)

---

## File Structure

```
filament-tracker/
  config.yaml          app manifest and options
  Dockerfile
  run.sh
  requirements.txt
  app/
    bambu.py           pure: entity state -> TrayState / tray weights / print phase
    db.py              Store: schema and all SQL
    tracker.py         pure rules: tray events, print lifecycle, assignment
    ha.py              HA websocket subscribe, REST state fetch, notify
    publish.py         MQTT discovery sensors
    web.py             FastAPI routes
    templates/         base.html, trays.html, spools.html, history.html
    main.py            wiring and startup reconcile
  tests/
    fixtures/          JSON captured from the live Home Assistant
    test_bambu.py  test_db.py  test_tracker_trays.py
    test_tracker_prints.py  test_ha.py  test_web.py  test_publish.py
```

---

### Task 1: Live fixtures and entity parsers

**Files:**
- Create: `tests/fixtures/*.json`, `app/bambu.py`, `tests/test_bambu.py`, `requirements.txt`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) TrayState(available: bool, empty: bool, serial: str | None, material: str, color_hex: str, name: str, active: bool = False)` (`active` is read from the external spool's `Active` attribute; always `False` for AMS trays)
  - `parse_tray(state: dict) -> TrayState` where `state` is a HA state object (`{"state": ..., "attributes": {...}}`)
  - `parse_tray_weights(state: dict) -> tuple[float | None, dict[str, float] | None]` returning `(total_g, grams_by_slot)`
  - `print_phase(status: str) -> Literal["active", "finished", "failed", "other"]`

- [ ] **Step 1: Capture fixtures (needs the user).** In Home Assistant, Developer tools > States, copy the full state and attributes of: one tray holding a Bambu spool, one tray holding a non-Bambu spool, one empty tray, the external spool, `Print weight` after a multi-colour print, `Print weight` after a single-colour print, `Task name`, `Print status`. Save each as `tests/fixtures/<name>.json` in HA state-object shape. Record the eight entity ids in `tests/fixtures/README.md`. `git init` the repo.

- [ ] **Step 2: Write failing tests in `tests/test_bambu.py`**

```python
def test_bambu_tray_has_serial():
    t = parse_tray(load("tray_bambu.json"))
    assert t.available and not t.empty and t.serial not in (None, "")

def test_untagged_tray_has_no_serial():
    # serial of all zeros or empty string means no tag
    assert parse_tray(load("tray_third_party.json")).serial is None

def test_empty_tray():
    assert parse_tray(load("tray_empty.json")).empty is True

@pytest.mark.parametrize("s", ["unavailable", "unknown"])
def test_unavailable_tray(s):
    assert parse_tray({"state": s, "attributes": {}}).available is False

def test_multicolour_weights_sum_to_total():
    total, by_slot = parse_tray_weights(load("print_weight_multi.json"))
    assert set(by_slot) <= {"ams1_tray1","ams1_tray2","ams1_tray3","ams1_tray4"}
    assert abs(sum(by_slot.values()) - total) < 0.5

def test_no_split_returns_none():
    assert parse_tray_weights({"state": "12.5", "attributes": {}}) == (12.5, None)

def test_non_numeric_total():
    assert parse_tray_weights({"state": "unknown", "attributes": {}}) == (None, None)

@pytest.mark.parametrize("status,phase", [
    ("prepare","active"),("running","active"),("pause","active"),
    ("finish","finished"),("failed","failed"),("idle","other"),("offline","other")])
def test_print_phase(status, phase):
    assert print_phase(status) == phase
```

- [ ] **Step 3: Run `pytest tests/test_bambu.py -v`.** Expected: FAIL, `app.bambu` not found.

- [ ] **Step 4: Implement `app/bambu.py`.** Per-tray keys on `Print weight` are expected in the form `AMS 1 Tray 2`; match with `^AMS (\d+) Tray (\d+)$` (case-insensitive) and map to `ams{n}_tray{m}`. If the captured fixture shows a different key form, change the pattern to match the fixture and note it in `tests/fixtures/README.md`. Attribute names for serial, type, colour, name and empty are read from the fixtures, not assumed.

- [ ] **Step 5: Run the tests.** Expected: PASS.

- [ ] **Step 6: Commit** `feat: bambu entity parsers with live fixtures`.

---

### Task 2: Store

**Files:**
- Create: `app/db.py`, `tests/test_db.py`

**Interfaces:**
- Produces `class Store(path: str)` (use `":memory:"` in tests) with:
  - `add_spool(brand, material, color_hex, start_g=1000.0, remaining_g=None, serial=None) -> int`
  - `get_spool(id) -> Spool`, `list_spools(include_archived=False) -> list[Spool]`, `spool_by_serial(serial) -> Spool | None`
  - `set_remaining(spool_id, grams)`, `archive(spool_id)`, `update_spool(id, **fields)`
  - `get_slot(slot) -> Slot`, `list_slots() -> list[Slot]`, `save_slot(slot: Slot)`
  - `open_print() -> Print | None`, `start_print(job_key, task_name, started_at) -> int`, `set_progress(print_id, progress)`, `close_print(print_id, outcome, progress, ended_at, needs_split=False, review=False)`
  - `add_usage(print_id, slot, spool_id, grams, estimated, state) -> int`, `held_usage(slot=None) -> list[Usage]`, `apply_usage(usage_id, spool_id)`, `list_prints(limit=50) -> list[Print]`
- Dataclasses: `Spool(id, brand, material, color_hex, serial, start_g, remaining_g, status, overdrawn)` with `status in {"tray","storage","archived"}`; `Slot(slot, spool_id, last_spool_id, loaded, serial, material, color_hex, emptied_in_print)`; `Print(id, job_key, task_name, started_at, ended_at, outcome, progress, needs_split, review)`; `Usage(id, print_id, slot, spool_id, grams, estimated, state)` with `state in {"applied","held"}`.
- Tables `spools`, `slots`, `prints`, `usage` mirror those dataclasses. `prints.job_key` and `spools.serial` are `UNIQUE`. The five slot rows are created on first open.

- [ ] **Step 1: Write failing tests**

```python
def test_five_slots_exist_on_open():
    assert [s.slot for s in Store(":memory:").list_slots()] == [
        "ams1_tray1","ams1_tray2","ams1_tray3","ams1_tray4","external"]

def test_new_spool_defaults():
    s = Store(":memory:"); sp = s.get_spool(s.add_spool("eSun","PLA+","#000000"))
    assert (sp.start_g, sp.remaining_g, sp.status) == (1000.0, 1000.0, "storage")

def test_part_used_spool():
    s = Store(":memory:")
    assert s.get_spool(s.add_spool("X","PETG","#888888", remaining_g=412)).remaining_g == 412

def test_set_remaining_clamps_at_zero():
    s = Store(":memory:"); i = s.add_spool("X","PLA","#fff"); s.set_remaining(i, -5)
    assert s.get_spool(i).remaining_g == 0

def test_start_print_is_idempotent_on_job_key():
    s = Store(":memory:")
    assert s.start_print("k","a","t0") == s.start_print("k","a","t0")

def test_only_one_open_print():
    s = Store(":memory:"); p = s.start_print("k","a","t0")
    assert s.open_print().id == p
    s.close_print(p, "finished", 100, "t1"); assert s.open_print() is None
```

- [ ] **Step 2: Run `pytest tests/test_db.py -v`.** Expected: FAIL.
- [ ] **Step 3: Implement `Store`.** `apply_usage` subtracts grams, clamps at 0 and sets `overdrawn` when grams exceeded what was left.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: sqlite store`.

---

### Task 3: Tray rules (load, unload, assign)

**Files:**
- Create: `app/tracker.py`, `tests/test_tracker_trays.py`

**Interfaces:**
- Consumes: `Store`, `TrayState`.
- Produces:
  - `@dataclass Action(kind: Literal["ask_spool","ask_runout","ask_split","publish"], slot: str | None = None, print_id: int | None = None)`
  - `on_tray(store, slot: str, tray: TrayState, printing: bool) -> list[Action]`
  - `assign(store, slot: str, spool_id: int | None, apply_held: bool = False) -> list[Action]`
  - `pick_list(store, slot: str) -> list[Spool]` ordered: the slot's `last_spool_id` first, then non-archived spools matching the slot's reported material and colour, then the rest
  - `resolve_runout(store, slot: str, ran_out: bool) -> list[Action]`
  - `reconcile(store, trays: dict[str, TrayState], printing: bool) -> list[Action]` calls `on_tray` for every slot

- [ ] **Step 1: Write failing tests.** Use a helper `tray(empty=False, serial=None, material="PLA", color="#000000", available=True)`.

```python
def test_untagged_load_asks_and_stays_unassigned():
    acts = on_tray(s, "ams1_tray2", tray(), printing=False)
    assert [a.kind for a in acts] == ["ask_spool", "publish"]
    assert s.get_slot("ams1_tray2").spool_id is None

def test_tagged_load_assigns_known_spool_silently():
    i = s.add_spool("Bambu","PLA","#ffffff", serial="ABC")
    acts = on_tray(s, "ams1_tray1", tray(serial="ABC"), printing=False)
    assert s.get_slot("ams1_tray1").spool_id == i and "ask_spool" not in kinds(acts)

def test_unknown_tag_creates_spool_from_printer_data():
    on_tray(s, "ams1_tray1", tray(serial="NEW", material="PETG", color="#112233"), False)
    sp = s.spool_by_serial("NEW")
    assert (sp.brand, sp.material, sp.color_hex, sp.remaining_g) == ("Bambu","PETG","#112233",1000.0)

def test_unload_when_idle_clears_silently_and_remembers():
    i = s.add_spool("eSun","PLA","#000"); assign(s, "ams1_tray3", i)
    acts = on_tray(s, "ams1_tray3", tray(empty=True), printing=False)
    slot = s.get_slot("ams1_tray3")
    assert (slot.spool_id, slot.last_spool_id) == (None, i)
    assert s.get_spool(i).status == "storage" and kinds(acts) == ["publish"]

def test_unload_while_printing_keeps_assignment_and_marks_runout_pending():
    i = s.add_spool("eSun","PLA","#000"); assign(s, "ams1_tray3", i)
    on_tray(s, "ams1_tray3", tray(empty=True), printing=True)
    slot = s.get_slot("ams1_tray3")                 # asked after the print (Task 4)
    assert slot.spool_id == i and slot.emptied_in_print is True

def test_unavailable_is_not_an_unload():            # Review Focus 2
    i = s.add_spool("eSun","PLA","#000"); assign(s, "ams1_tray3", i)
    assert on_tray(s, "ams1_tray3", tray(available=False), False) == []
    assert s.get_slot("ams1_tray3").spool_id == i

def test_repeat_of_same_state_does_nothing():
    on_tray(s, "ams1_tray2", tray(), False)
    assert on_tray(s, "ams1_tray2", tray(), False) == []

def test_pick_list_puts_last_spool_first():
    a = s.add_spool("A","PETG","#111"); b = s.add_spool("B","PLA","#000")
    assign(s, "ams1_tray2", a); on_tray(s, "ams1_tray2", tray(empty=True), False)
    on_tray(s, "ams1_tray2", tray(material="PLA", color="#000"), False)
    assert [x.id for x in pick_list(s, "ams1_tray2")][:2] == [a, b]

def test_two_loads_ask_per_slot_and_assigning_moves_a_spool():   # Review Focus 5
    a1 = on_tray(s, "ams1_tray1", tray(), False); a2 = on_tray(s, "ams1_tray2", tray(), False)
    assert (a1[0].slot, a2[0].slot) == ("ams1_tray1", "ams1_tray2")
    i = s.add_spool("A","PLA","#000"); assign(s, "ams1_tray1", i)
    assert s.get_slot("ams1_tray2").spool_id is None
    assign(s, "ams1_tray2", i)
    assert s.get_slot("ams1_tray1").spool_id is None and s.get_slot("ams1_tray2").spool_id == i

def test_runout_yes_zeroes_and_archives():
    i = s.add_spool("A","PLA","#000"); assign(s, "ams1_tray1", i)
    resolve_runout(s, "ams1_tray1", True)
    sp = s.get_spool(i); assert (sp.remaining_g, sp.status) == (0, "archived")
```

- [ ] **Step 2: Run `pytest tests/test_tracker_trays.py -v`.** Expected: FAIL.
- [ ] **Step 3: Implement the functions in `app/tracker.py`.** `on_tray` compares the incoming `TrayState` with the saved `Slot` and acts only on a change. The `external` slot is never auto-cleared: for `slot == "external"`, `on_tray` only saves the reported material and colour.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: tray load, unload and assignment rules`.

---

### Task 4: Print lifecycle and deduction

**Files:**
- Modify: `app/tracker.py`
- Create: `tests/test_tracker_prints.py`

**Interfaces:**
- Consumes: Task 2 `Store`, Task 3 `Action`, `assign`.
- Produces:
  - `on_print_status(store, phase: str, task_name: str, progress: float, total_g: float | None, by_slot: dict[str, float] | None, external_active: bool, now: str) -> list[Action]`
  - `split_print(store, print_id: int, grams_by_slot: dict[str, float]) -> list[Action]`
  - `job_key = f"{task_name}|{started_at}"`

Rules `on_print_status` implements:
- `phase == "active"` and no open print: `start_print`. Open print already exists: do nothing.
- `phase in ("finished","failed")` and an open print exists: close it and write usage. No open print: do nothing.
- Grams per slot: `by_slot` if given; else if exactly one AMS slot is loaded and assigned or `external_active`, the whole `total_g` goes to that slot; else `needs_split`.
- Failed print: each slot's grams × `progress / 100`, usage `estimated=True`.
- Slot has a spool: usage `applied`. Slot has none: usage `held` with `spool_id=None`.
- Any slot that went empty during this print: emit `ask_runout` for it and set `review=True`.
- `assign(..., apply_held=True)` applies every held usage for that slot to the spool.

- [ ] **Step 1: Write failing tests**

```python
def start(): on_print_status(s, "active", "bracket_v3", 0, None, None, False, "t0")

def test_multicolour_finish_deducts_per_tray():
    a = spool_in("ams1_tray1"); b = spool_in("ams1_tray2"); start()
    on_print_status(s, "finished", "bracket_v3", 100, 50.0,
                    {"ams1_tray1": 30.0, "ams1_tray2": 20.0}, False, "t1")
    assert (rem(a), rem(b)) == (970.0, 980.0)

def test_failed_print_deducts_by_progress_as_estimate():
    a = spool_in("ams1_tray1"); start()
    on_print_status(s, "failed", "bracket_v3", 40, 50.0, {"ams1_tray1": 50.0}, False, "t1")
    assert rem(a) == 980.0 and s.list_prints()[0].outcome == "failed"
    assert usages()[0].estimated is True

def test_single_tray_total_without_split():
    a = spool_in("ams1_tray1"); start()
    on_print_status(s, "finished", "x", 100, 12.0, None, False, "t1")
    assert rem(a) == 988.0

def test_external_spool_gets_total():
    a = spool_in("external"); start()
    on_print_status(s, "finished", "x", 100, 12.0, None, True, "t1")
    assert rem(a) == 988.0

def test_no_split_with_two_trays_is_held_and_asked():
    spool_in("ams1_tray1"); spool_in("ams1_tray2"); start()
    acts = on_print_status(s, "finished", "x", 100, 50.0, None, False, "t1")
    assert s.list_prints()[0].needs_split and "ask_split" in kinds(acts) and usages() == []

@pytest.mark.parametrize("total", [0.0, None])               # Review Focus 3
def test_zero_or_missing_weight_is_needs_split(total):
    a = spool_in("ams1_tray1"); start()
    acts = on_print_status(s, "finished", "x", 100, total, None, False, "t1")
    assert rem(a) == 1000.0 and s.list_prints()[0].needs_split and "ask_split" in kinds(acts)

def test_unassigned_tray_usage_is_held_then_applied_on_assign():
    on_tray(s, "ams1_tray4", tray(), False); start()
    on_print_status(s, "finished", "bracket_v3", 100, 42.0, {"ams1_tray4": 42.0}, False, "t1")
    assert s.held_usage("ams1_tray4")[0].grams == 42.0
    i = s.add_spool("A","PETG","#888"); assign(s, "ams1_tray4", i, apply_held=True)
    assert rem(i) == 958.0 and s.held_usage("ams1_tray4") == []

def test_counted_once_across_restart():                      # Review Focus 1
    a = spool_in("ams1_tray1"); start()
    start()                                                  # replayed 'active' after restart
    for _ in range(2):                                       # replayed 'finished'
        on_print_status(s, "finished", "x", 100, 10.0, {"ams1_tray1": 10.0}, False, "t1")
    assert rem(a) == 990.0 and len(s.list_prints()) == 1

def test_overdraw_clamps_and_flags():                        # Review Focus 4
    a = spool_in("ams1_tray1", remaining=30.0); start()
    on_print_status(s, "finished", "x", 100, 42.0, {"ams1_tray1": 42.0}, False, "t1")
    sp = s.get_spool(a); assert (sp.remaining_g, sp.overdrawn) == (0, True)
    assert usages()[0].grams == 42.0

def test_tray_emptied_mid_print_asks_runout_and_flags_review():
    a = spool_in("ams1_tray1"); start()
    on_tray(s, "ams1_tray1", tray(empty=True), printing=True)
    acts = on_print_status(s, "finished", "x", 100, 10.0, {"ams1_tray1": 10.0}, False, "t1")
    assert "ask_runout" in kinds(acts) and s.list_prints()[0].review

def test_split_print_applies_and_clears_flag():
    a = spool_in("ams1_tray1"); b = spool_in("ams1_tray2"); start()
    on_print_status(s, "finished", "x", 100, 50.0, None, False, "t1")
    split_print(s, s.list_prints()[0].id, {"ams1_tray1": 35.0, "ams1_tray2": 15.0})
    assert (rem(a), rem(b)) == (965.0, 985.0) and not s.list_prints()[0].needs_split
```

- [ ] **Step 2: Run `pytest tests/test_tracker_prints.py -v`.** Expected: FAIL.
- [ ] **Step 3: Implement `on_print_status` and `split_print`.** The open print row in the database is the only memory of "a print is running"; nothing is kept in process memory.
- [ ] **Step 4: Run `pytest -v`.** Expected: all PASS.
- [ ] **Step 5: Commit** `feat: print lifecycle and deduction`.

---

### Task 5: Home Assistant connection and notifications

**Files:**
- Create: `app/ha.py`, `app/main.py`, `tests/test_ha.py`

**Interfaces:**
- Consumes: parsers, `Store`, `on_tray`, `on_print_status`, `reconcile`, `Action`.
- Produces:
  - `@dataclass Config(tray_entities: dict[str, str], print_status_entity, print_progress_entity, print_weight_entity, task_name_entity, notify_service: str, panel_url: str)` loaded from `/data/options.json`; `tray_entities` maps slot name to entity id and includes `external`
  - `class HA(token: str, ws_url="ws://supervisor/core/websocket", rest_url="http://supervisor/core/api")` with `async get_states(entity_ids) -> dict[str, dict]`, `async subscribe(entity_ids, callback)`, `async notify(service, title, message, tag, url)`
  - `class Runner(store, ha, cfg)` with `async handle_state(entity_id, state)` and `async start()`; `Runner.on_actions: Callable[[list[Action]], Awaitable]` hook used by Task 7
- Token comes from the `SUPERVISOR_TOKEN` environment variable.

Notification copy, exact:
- `ask_spool`: title `Tray {n} loaded`, message `Which spool went in?` (`External spool` in place of `Tray {n}` for `external`)
- `ask_runout`: title `Tray {n} emptied during print`, message `Did the spool run out?`
- `ask_split`: title `Print needs splitting`, message `{task_name}: enter grams per tray.`
- Every notification carries `tag = f"filament_{kind}_{slot or print_id}"` so a repeat replaces the earlier one, and `url = cfg.panel_url`.

- [ ] **Step 1: Write failing tests** against a `FakeHA` that records `notify` calls and serves fixture states.

```python
async def test_start_reconciles_trays_before_subscribing():
    fake.states = fixtures_all_trays(tray2_untagged=True)
    await Runner(s, fake, cfg).start()
    assert fake.notified[0].title == "Tray 2 loaded" and fake.calls[:2] == ["get_states","subscribe"]

async def test_print_weight_is_read_at_end_of_print():
    r = await started_runner()
    await r.handle_state(cfg.print_status_entity, {"state": "running", "attributes": {}})
    fake.states[cfg.print_weight_entity] = load("print_weight_single.json")
    await r.handle_state(cfg.print_status_entity, {"state": "finish", "attributes": {}})
    assert s.list_prints()[0].outcome == "finished"

async def test_notification_tag_is_per_slot():
    r = await started_runner()
    await r.handle_state(cfg.tray_entities["ams1_tray1"], load("tray_third_party.json"))
    await r.handle_state(cfg.tray_entities["ams1_tray2"], load("tray_third_party.json"))
    assert {n.tag for n in fake.notified} == {"filament_ask_spool_ams1_tray1","filament_ask_spool_ams1_tray2"}

async def test_progress_is_remembered_for_failed_print():
    r = await started_runner(spool_in_tray1=True)
    await r.handle_state(cfg.print_status_entity, {"state": "running", "attributes": {}})
    await r.handle_state(cfg.print_progress_entity, {"state": "40", "attributes": {}})
    fake.states[cfg.print_weight_entity] = {"state": "50", "attributes": {}}
    await r.handle_state(cfg.print_status_entity, {"state": "failed", "attributes": {}})
    assert usages()[0].grams == 20.0
```

- [ ] **Step 2: Run `pytest tests/test_ha.py -v`.** Expected: FAIL.
- [ ] **Step 3: Implement `ha.py` and `Runner`.** `HA.subscribe` uses the websocket `subscribe_trigger` command with a state trigger on the listed entities and reconnects with backoff; after every reconnect `Runner` runs `reconcile` again. Last seen progress is stored on the open print row, not in memory. `HA.notify` calls `POST /services/notify/{service}` with `{"title","message","data":{"tag","url","clickAction": url}}`.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: home assistant connection and notifications`.

---

### Task 6: Pages

**Files:**
- Create: `app/web.py`, `app/templates/{base,trays,spools,history}.html`, `tests/test_web.py`

**Interfaces:**
- Consumes: `Store`, `assign`, `pick_list`, `resolve_runout`, `split_print`.
- Produces: `create_app(store, on_change: Callable[[], Awaitable]) -> FastAPI`. `on_change` is awaited after every write so Task 7 can republish.
- All links and form actions are relative (no leading `/`), because ingress serves the app under a path prefix.

Routes:

| Method and path | Does |
| --- | --- |
| `GET ./` | Trays page: five slots, each with spool name, grams and a `Change` / `Pick spool` control; banners for held usage, run-out questions and prints needing a split |
| `GET slot/{slot}/pick` | Pick list in `pick_list` order plus `New spool` and `Nothing loaded` |
| `POST slot/{slot}/assign` | Form `spool_id` (blank = none), `apply_held` checkbox, ticked by default when held usage exists |
| `POST slot/{slot}/runout` | Form `ran_out=yes|no` |
| `GET spools`, `POST spools`, `POST spools/{id}`, `POST spools/{id}/archive` | List, add, edit, archive |
| `POST spools/{id}/reweigh` | Form `gross_g`, `reel_g`; sets remaining to `gross_g - reel_g`, clamped at 0 |
| `GET history` | Prints newest first; `needs_split`, `review` and estimated records at the top |
| `POST prints/{id}/split` | Form `grams_<slot>` per AMS slot |
| `POST usage/{id}` | Form `grams`; edits a usage record and adjusts the spool by the difference |

- [ ] **Step 1: Write failing tests** with FastAPI `TestClient`.

```python
def test_trays_page_shows_unassigned_and_held_banner():
    make_held(s, "ams1_tray4", "bracket_v3", 42.0)
    html = client.get("/").text
    assert "UNASSIGNED" in html and "bracket_v3, 42 g on Tray 4" in html

def test_assign_with_apply_held():
    make_held(s, "ams1_tray4", "bracket_v3", 42.0); i = s.add_spool("A","PETG","#888")
    client.post("/slot/ams1_tray4/assign", data={"spool_id": i, "apply_held": "on"})
    assert s.get_spool(i).remaining_g == 958.0

def test_reweigh():
    i = s.add_spool("A","PLA","#000")
    client.post(f"/spools/{i}/reweigh", data={"gross_g": 640, "reel_g": 228})
    assert s.get_spool(i).remaining_g == 412.0

def test_new_spool_form_defaults_to_1000():
    assert 'name="start_g" value="1000"' in client.get("/spools").text

def test_edit_usage_adjusts_spool_by_difference():
    u, i = make_applied(s, grams=20.0)          # spool now 980
    client.post(f"/usage/{u}", data={"grams": 35})
    assert s.get_spool(i).remaining_g == 965.0

def test_no_absolute_links():
    for path in ("/", "/spools", "/history"):
        assert 'href="/' not in client.get(path).text and 'action="/' not in client.get(path).text
```

- [ ] **Step 2: Run `pytest tests/test_web.py -v`.** Expected: FAIL.
- [ ] **Step 3: Implement routes and templates.** Single-column layout, colour swatch from `color_hex`, tap targets at least 44 px high. POST routes redirect (303) to the page they came from.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: trays, spools and history pages`.

---

### Task 7: Sensors over MQTT discovery

**Files:**
- Create: `app/publish.py`, `tests/test_publish.py`
- Modify: `app/main.py` (call `Publisher.sync` from `Runner.on_actions` and from the web `on_change`)

**Interfaces:**
- Consumes: `Store`.
- Produces:
  - `discovery_messages(store) -> list[tuple[str, str | None]]` (topic, JSON payload; payload `None` removes the entity), pure
  - `class Publisher(client)` with `async sync(store)` which publishes the messages, retained
- Broker host, port and credentials come from `GET http://supervisor/services/mqtt` with the Supervisor token. If that call fails, the app logs `MQTT not available, sensors disabled` once and runs without sensors.

Topics and payloads:
- Spool: config `homeassistant/sensor/filament_tracker/spool_{id}/config`, state `filament_tracker/spool_{id}/state`. Config has `name = "{brand} {material}"`, `unique_id = "filament_tracker_spool_{id}"`, `unit_of_measurement = "g"`, `device_class = "weight"`, `state_class = "measurement"`, attributes topic carrying `brand`, `material`, `color_hex`, `slot`.
- Slot: same pattern with `slot_{slot}`; state is the loaded spool's grams, or empty string when nothing is assigned.
- All entities share one device: `identifiers = ["filament_tracker"]`, `name = "Filament Tracker"`.

- [ ] **Step 1: Write failing tests**

```python
def test_active_spool_gets_config_and_state():
    i = s.add_spool("eSun","PLA+","#000000", remaining_g=612)
    msgs = dict(discovery_messages(s))
    cfg = json.loads(msgs[f"homeassistant/sensor/filament_tracker/spool_{i}/config"])
    assert cfg["unit_of_measurement"] == "g" and cfg["unique_id"] == f"filament_tracker_spool_{i}"
    assert msgs[f"filament_tracker/spool_{i}/state"] == "612"

def test_archived_spool_is_removed():
    i = s.add_spool("A","PLA","#000"); s.archive(i)
    assert dict(discovery_messages(s))[f"homeassistant/sensor/filament_tracker/spool_{i}/config"] is None

def test_slot_sensor_reflects_assignment():
    i = s.add_spool("A","PLA","#000", remaining_g=240); assign(s, "ams1_tray2", i)
    assert dict(discovery_messages(s))["filament_tracker/slot_ams1_tray2/state"] == "240"
```

- [ ] **Step 2: Run `pytest tests/test_publish.py -v`.** Expected: FAIL.
- [ ] **Step 3: Implement `publish.py` and wire it in `main.py`.**
- [ ] **Step 4: Run `pytest -v`.** Expected: all PASS.
- [ ] **Step 5: Commit** `feat: mqtt discovery sensors`.

---

### Task 8: Package as a Home Assistant app and accept on the real printer

**Files:**
- Create: `config.yaml`, `Dockerfile`, `run.sh`, `README.md`

**Interfaces:**
- Consumes: `main.py` entry point `python -m app.main`, which starts `Runner` and serves `create_app` with uvicorn on port 8099.

`config.yaml` values, exact:
- `name: Filament Tracker`, `slug: filament_tracker`, `version: 0.1.0`, `arch: [aarch64, amd64]`, `init: false`
- `ingress: true`, `ingress_port: 8099`, `panel_title: Filament`, `panel_icon: mdi:printer-3d-nozzle`
- `homeassistant_api: true`, `services: ["mqtt:want"]`
- `options` and `schema` for every `Config` field in Task 5. Entity ids default to the ones recorded in `tests/fixtures/README.md`. `notify_service` has no default and is required. `panel_url` defaults to `/hassio/ingress/local_filament_tracker`.

- [ ] **Step 1: Write the four files.** `README.md` lists the install steps below and the options.
- [ ] **Step 2: Install.** Copy the folder to the Home Assistant `addons/filament_tracker/` share, reload the app store, install `Filament Tracker` from Local apps, set `notify_service` to the phone's notify service, start it.
- [ ] **Step 3: Verify start-up.** The app log shows `connected to Home Assistant` and `reconciled 5 slots`. `Filament` appears in the sidebar and opens the Trays page. If the notification link opens the wrong page, correct `panel_url` to the address the sidebar entry uses.
- [ ] **Step 4: Accept on the printer (needs the user).** Each line must hold:
  - Load a non-Bambu spool: phone notification arrives, pick list opens, spool shows in the tray.
  - Load a Bambu spool: it appears assigned with no notification.
  - Single-colour print finishes: spool drops by the grams Bambu Studio reported, within 1 g.
  - Two-colour print finishes: each spool drops by its own share.
  - Cancel a print at roughly 30%: an estimated record appears in History.
  - Pull a spool out while idle: tray shows empty, no notification, spool in storage.
  - Restart the app during a print: one record for that print when it ends.
  - `sensor.filament_tracker_*` entities exist and match the Spools page.
- [ ] **Step 5: Record findings.** Note in `README.md` whether the external spool's `Empty` attribute changed on its own, and whether an AMS backup switch showed in the per-tray figures. These were left open by the spec.
- [ ] **Step 6: Commit** `feat: package as home assistant app`.
