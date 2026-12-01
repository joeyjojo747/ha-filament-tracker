# AMS Picture Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Draw the AMS with its loaded spools, in colour with fill rings, at the top of the Trays page. An `ams_model` option picks which outline is drawn.

**Architecture:** A pure helper in `web.py` turns slots and spools into a list of per-slot view dicts. A Jinja partial `ams.html` draws them as one inline SVG. `Config` gains `ams_model`, and `create_app` takes it as a keyword argument.

**Tech Stack:** FastAPI, Jinja2, inline SVG, pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-ams-picture-design.md`

## Global Constraints
- Slot names stay exactly `ams1_tray1`..`ams1_tray4`, `external`. No new printer reads or service calls.
- `ams_model` values: `ams` (default), `ams_2_pro`. Anything else falls back to `ams`.
- All links are relative (`{{ root }}slot/<slot>/pick`). Tap targets are at least 44 px.
- Fill = `remaining_g / start_g`, limited to 0..1. `start_g <= 0` gives 0.

## Review Focus
- Spool with `start_g` 0 or `remaining_g` > `start_g` (reweighed up): fill stays within 0..1, with no divide-by-zero. Covered by `test_ams_view_fill_clamps`.
- Loaded but unassigned slot: drawn in the AMS colour, label "?", no ring. Covered by `test_ams_view_states`.
- Empty slot: shown as hollow, label "empty". Covered by `test_ams_view_states`.
- Bad `ams_model` in options.json: falls back to `ams`. Covered by `test_config_ams_model_default_and_fallback`.
- Links inside the SVG are relative: the existing `test_no_absolute_links` already loads `/`.

---

### Task 1: AMS picture on the Trays page, with the ams_model option

**Files:**
- Modify: `filament_tracker/app/ha.py` (Config gets `ams_model: str = "ams"`, and `load` reads it)
- Modify: `filament_tracker/config.yaml` (options `ams_model: ams`, schema `ams_model: list(ams|ams_2_pro)`), version `0.3.0`
- Modify: `filament_tracker/app/web.py` (`ams_view`, `create_app(..., ams_model="ams")`, pass to trays.html)
- Modify: `filament_tracker/app/main.py` (`create_app(store, republish, ams_model=cfg.ams_model)`)
- Create: `filament_tracker/app/templates/ams.html`; include it at the top of `trays.html`; CSS in `base.html`
- Modify: `filament_tracker/DOCS.md` (options row), `filament_tracker/CHANGELOG.md` (0.3.0)
- Test: `tests/test_web.py`, `tests/test_package.py`

**Interfaces:**
- Produces: `ams_view(slots: list[Slot], spools: dict[int, Spool]) -> list[dict]`. There is one dict per slot in SLOTS order, with keys `slot`, `label` ("T1".."T4", "Ext"), `color` (hex or ""), `state` ("assigned" | "unassigned" | "empty"), `fill` (float 0..1, or None unless assigned), `text` ("612 g" | "?" | "empty").
- Produces: `AMS_MODELS = ("ams", "ams_2_pro")` in `ha.py`.

- [ ] **Step 1: Write failing tests**
  - `test_ams_view_states`: an assigned spool (start 1000, remaining 250) gives `state == "assigned"`, `fill == 0.25`, `text == "250 g"`. A loaded but unassigned slot with colour `#888888` gives `state "unassigned"`, `color "#888888"`, `fill None`, `text "?"`. A slot never seen or not loaded gives `state "empty"`, `text "empty"`. The labels are `["T1","T2","T3","T4","Ext"]`.
  - `test_ams_view_fill_clamps`: `start_g=0` gives fill 0. `remaining_g=1200, start_g=1000` gives fill 1.0.
  - `test_trays_page_draws_ams`: the page has `<svg`, `class="ams ams-ams"`, and `href="slot/ams1_tray1/pick"` (root is "./", so expect `./slot/ams1_tray1/pick`). A client built with `create_app(s, on_change, ams_model="ams_2_pro")` gives `ams-ams_2_pro`.
  - `test_config_ams_model_default_and_fallback` (test_package): the config.yaml options load `ams_model == "ams"`. With `"ams_model": "bogus"` it falls back to `"ams"`. With `ams_2_pro` it stays `ams_2_pro`.
- [ ] **Step 2:** `pytest tests/test_web.py tests/test_package.py -v` gives FAIL (ImportError / missing markup).
- [ ] **Step 3: Implement.** The SVG is drawn by `ams.html`. The body is a rounded rectangle; `ams_2_pro` adds a lid band and a display strip, so the two models look different. There are 4 spool bays left to right, each with a spool disc in `color`. A background ring and an arc ring sized by `fill` (`stroke-dasharray` on a circle with `pathLength="100"`) show the fill level. Below each bay are the label and text. A separate small holder on the right is for Ext. Each bay is wrapped in `<a href="{{ root }}slot/{{ v.slot }}/pick">`. Colours use CSS variables so the drawing works in dark mode.
- [ ] **Step 4:** `pytest -v` gives all PASS.
- [ ] **Step 5: Commit** `feat: AMS picture with fill rings on the Trays page (ams_model option), 0.3.0`
