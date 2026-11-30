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
