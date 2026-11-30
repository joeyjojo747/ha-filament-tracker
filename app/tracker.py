"""Pure rules: tray events, assignment, print lifecycle. Takes plain values and a Store."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.bambu import TrayState
from app.db import Slot, Spool, Store

EXTERNAL = "external"


@dataclass
class Action:
    kind: Literal["ask_spool", "ask_runout", "ask_split", "publish"]
    slot: str | None = None
    print_id: int | None = None


def _same_colour(a: str, b: str) -> bool:
    return (a or "").strip().upper() == (b or "").strip().upper()


def _release(store: Store, slot: Slot) -> None:
    """Take the slot's spool out to storage, remembering it as the last spool."""
    if slot.spool_id is not None:
        sp = store.get_spool(slot.spool_id)
        if sp is not None and sp.status != "archived":
            store.update_spool(sp.id, status="storage")
        slot.last_spool_id = slot.spool_id
        slot.spool_id = None


def _place(store: Store, slot: Slot, spool_id: int) -> None:
    """Put a spool in this slot, taking it out of any other slot first."""
    for other in store.list_slots():
        if other.slot != slot.slot and other.spool_id == spool_id:
            other.spool_id = None
            store.save_slot(other)
    slot.spool_id = spool_id
    store.update_spool(spool_id, status="tray")


def on_tray(store: Store, slot: str, tray: TrayState, printing: bool) -> list[Action]:
    if not tray.available:
        return []  # printer off or entity unavailable: not an unload
    cur = store.get_slot(slot)

    if slot == EXTERNAL:  # never auto-cleared; only remember what the printer reports
        if not tray.empty and (cur.material != tray.material or not _same_colour(cur.color_hex, tray.color_hex)):
            cur.material, cur.color_hex = tray.material, tray.color_hex
            store.save_slot(cur)
        return []

    if tray.empty:
        if cur.loaded is False:
            return []
        cur.loaded, cur.serial = False, None
        if printing and cur.spool_id is not None:
            cur.last_spool_id = cur.spool_id  # kept assigned; asked about after the print
            cur.emptied_in_print = True
        else:
            _release(store, cur)
        store.save_slot(cur)
        return [Action("publish", slot=slot)]

    unchanged = (cur.loaded is True and cur.serial == tray.serial
                 and cur.material == tray.material and _same_colour(cur.color_hex, tray.color_hex))
    if unchanged:
        return []

    if cur.loaded is True or not cur.emptied_in_print:
        # A different spool than the one we knew about (or first sighting): unload first.
        # A spool that emptied mid-print stays assigned so the print's grams still land on it.
        _release(store, cur)
    cur.loaded, cur.serial = True, tray.serial
    cur.material, cur.color_hex = tray.material, tray.color_hex

    if tray.serial:
        sp = store.spool_by_serial(tray.serial)
        spool_id = sp.id if sp else store.add_spool(
            "Bambu", tray.material, tray.color_hex, serial=tray.serial)
        _place(store, cur, spool_id)
        store.save_slot(cur)
        return [Action("publish", slot=slot)]

    store.save_slot(cur)
    return [Action("ask_spool", slot=slot), Action("publish", slot=slot)]


def assign(store: Store, slot: str, spool_id: int | None, apply_held: bool = False) -> list[Action]:
    cur = store.get_slot(slot)
    if cur.spool_id is not None and cur.spool_id != spool_id:
        _release(store, cur)
    if spool_id is not None:
        _place(store, cur, spool_id)
    store.save_slot(cur)
    if apply_held and spool_id is not None:
        for u in store.held_usage(slot):
            store.apply_usage(u.id, spool_id)
    return [Action("publish", slot=slot)]


def pick_list(store: Store, slot: str) -> list[Spool]:
    cur = store.get_slot(slot)
    spools = store.list_spools()
    first = [sp for sp in spools if sp.id == cur.last_spool_id]
    rest = [sp for sp in spools if sp.id != cur.last_spool_id]
    matching = [sp for sp in rest
                if cur.material and sp.material.upper() == cur.material.upper()
                and _same_colour(sp.color_hex, cur.color_hex)]
    others = [sp for sp in rest if sp not in matching]
    return first + matching + others


def resolve_runout(store: Store, slot: str, ran_out: bool) -> list[Action]:
    cur = store.get_slot(slot)
    target = cur.last_spool_id if cur.emptied_in_print and cur.last_spool_id else cur.spool_id
    if target is not None:
        if ran_out:
            store.update_spool(target, remaining_g=0, status="archived")
        else:
            store.update_spool(target, status="storage")
        if cur.spool_id == target:
            cur.spool_id = None
            cur.last_spool_id = None if ran_out else target
    cur.emptied_in_print = False
    store.save_slot(cur)
    return [Action("publish", slot=slot)]


def reconcile(store: Store, trays: dict[str, TrayState], printing: bool) -> list[Action]:
    actions: list[Action] = []
    for slot, tray in trays.items():
        actions += on_tray(store, slot, tray, printing)
    return actions


AMS_SLOTS = ("ams1_tray1", "ams1_tray2", "ams1_tray3", "ams1_tray4")


def _usage_rows(store: Store, grams_by_slot: dict[str, float], estimated: bool) -> list[tuple]:
    rows = []
    for slot, grams in grams_by_slot.items():
        if grams is None or grams <= 0:
            continue
        spool_id = store.get_slot(slot).spool_id
        rows.append((slot, spool_id, float(grams), estimated, "applied" if spool_id is not None else "held"))
    return rows


def _whole_print_slot(store: Store, external_active: bool) -> str | None:
    """The one slot a print without a per-tray split can only have used, or None."""
    if external_active:
        return EXTERNAL
    loaded = [s.slot for s in store.list_slots()
              if s.slot in AMS_SLOTS and (s.loaded or s.emptied_in_print)]
    return loaded[0] if len(loaded) == 1 else None


def on_print_status(store: Store, phase: str, task_name: str, progress: float,
                    total_g: float | None, by_slot: dict[str, float] | None,
                    external_active: bool, now: str) -> list[Action]:
    open_ = store.open_print()
    if phase == "active":
        if open_ is None:
            store.start_print(f"{task_name}|{now}", task_name, now)
        if by_slot:
            on_print_weight(store, by_slot)
        return []
    if phase not in ("finished", "failed") or open_ is None:
        return []
    if by_slot:
        on_print_weight(store, by_slot)
    open_ = store.get_print(open_.id)
    if open_.split:
        # the split seen while printing wins: the live attribute vanishes seconds after it appears
        by_slot = open_.split
        total_g = total_g or sum(by_slot.values())

    failed = phase == "failed"
    factor = max(0.0, min(float(progress or 0), 100.0)) / 100.0 if failed else 1.0

    grams: dict[str, float] | None = None
    if total_g:  # 0 or None means nothing usable was reported
        if by_slot:
            grams = dict(by_slot)
        else:
            only = _whole_print_slot(store, external_active)
            if only is not None:
                grams = {only: float(total_g)}

    runout = [s.slot for s in store.list_slots() if s.emptied_in_print]
    needs_split = grams is None
    rows = [] if needs_split else _usage_rows(
        store, {k: v * factor for k, v in grams.items()}, estimated=failed)

    closed = store.close_print(open_.id, "failed" if failed else "finished", progress, now,
                               needs_split=needs_split, review=bool(runout) or open_.review, usages=rows)
    if not closed:
        return []
    actions = [Action("ask_runout", slot=slot) for slot in runout]
    if needs_split:
        actions.append(Action("ask_split", print_id=open_.id))
    actions.append(Action("publish"))
    return actions


def on_print_weight(store: Store, by_slot: dict[str, float] | None) -> list[Action]:
    """A per-tray split seen while printing. The first one is kept; a different one later
    (e.g. a spool ran out and the AMS switched) flags the print for review."""
    open_ = store.open_print()
    if open_ is None or not by_slot:
        return []
    if store.note_split(open_.id, by_slot) == "changed":
        store.set_print_flags(open_.id, review=True)
    return []


def split_print(store: Store, print_id: int, grams_by_slot: dict[str, float]) -> list[Action]:
    """Grams typed in by the owner for a print that had no per-tray split. Used as entered."""
    if store.record_split(print_id, _usage_rows(store, grams_by_slot, estimated=False)):
        return [Action("publish")]
    return []
