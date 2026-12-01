"""Pure rules: tray events, assignment, print lifecycle. Takes plain values and a Store."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.bambu import TrayState
from app.db import Slot, Spool, Store

EXTERNAL = "external"


@dataclass
class Action:
    kind: Literal["ask_spool", "ask_runout", "ask_split", "publish",
                  "tag_linked", "tag_taken", "tag_unknown", "tag_assigned", "tag_choose_tray", "tag_open"]
    slot: str | None = None
    print_id: int | None = None
    spool_id: int | None = None


def _same_colour(a: str, b: str) -> bool:
    return (a or "").strip().upper() == (b or "").strip().upper()


def _release(store: Store, slot: Slot) -> None:
    """Take the slot's spool out to storage, remembering it as the last spool.

    While a run-out question is waiting, last_spool_id keeps pointing at the spool that
    ran out, so the answer acts on that spool and never on a replacement.
    """
    if slot.spool_id is not None:
        sp = store.get_spool(slot.spool_id)
        if sp is not None and sp.status != "archived":
            store.update_spool(sp.id, status="storage")
        if not slot.emptied_in_print:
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


def _new_bambu_spool(store: Store, tray: TrayState) -> int:
    """A tagged spool seen for the first time starts at the AMS's estimate of what is left,
    when it has one; after that only prints and the owner change its weight."""
    start = tray.label_g or 1000.0
    remaining = start * tray.remain_pct / 100 if tray.remain_pct is not None else None
    return store.add_spool("Bambu", tray.material, tray.color_hex, start_g=start,
                           remaining_g=remaining, serial=tray.serial)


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
        open_ = store.open_print() if printing else None
        if open_ is not None and cur.emptied_print_id == open_.id:
            pass  # tray flapping while the owner feeds a spool: the first emptying is what counts
        elif open_ is not None and cur.spool_id is not None:
            # ran out mid-print: kept on record, its grams for this print land on it,
            # and the owner is asked after the print
            cur.last_spool_id = cur.spool_id
            cur.emptied_in_print = True
            cur.emptied_print_id = open_.id
        else:
            _release(store, cur)
        store.save_slot(cur)
        return [Action("publish", slot=slot)]

    unchanged = (cur.loaded is True and cur.serial == tray.serial
                 and cur.material == tray.material and _same_colour(cur.color_hex, tray.color_hex))
    if unchanged:
        return []

    _release(store, cur)  # a different spool than the one we knew about (or first sighting)
    cur.loaded, cur.serial = True, tray.serial
    cur.material, cur.color_hex = tray.material, tray.color_hex

    if tray.serial:
        sp = store.spool_by_serial(tray.serial)
        spool_id = sp.id if sp else _new_bambu_spool(store, tray)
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
        if cur.spool_id == target:  # still on record in the tray: take it out
            cur.spool_id = None
            if not ran_out:
                store.update_spool(target, status="storage")
        if ran_out:
            store.update_spool(target, remaining_g=0, status="archived")
            if cur.last_spool_id == target:
                cur.last_spool_id = None
        else:
            cur.last_spool_id = target
    cur.emptied_in_print = False
    store.save_slot(cur)
    return [Action("publish", slot=slot)]


def reconcile(store: Store, trays: dict[str, TrayState], printing: bool) -> list[Action]:
    actions: list[Action] = []
    for slot, tray in trays.items():
        actions += on_tray(store, slot, tray, printing)
    return actions


AMS_SLOTS = ("ams1_tray1", "ams1_tray2", "ams1_tray3", "ams1_tray4")


def _slot_spools(store: Store, print_id: int) -> dict[str, int | None]:
    """Which spool each slot's grams belong to for this print: the spool that ran out
    during it, else the spool assigned now."""
    out = {}
    for sl in store.list_slots():
        ran_out_here = sl.emptied_print_id == print_id and sl.last_spool_id is not None
        out[sl.slot] = sl.last_spool_id if ran_out_here else sl.spool_id
    return out


def _usage_rows(slot_spools: dict[str, int | None], grams_by_slot: dict[str, float],
                estimated: bool) -> list[tuple]:
    rows = []
    for slot, grams in grams_by_slot.items():
        if grams is None or grams <= 0:
            continue
        spool_id = slot_spools.get(slot)
        rows.append((slot, spool_id, float(grams), estimated, "applied" if spool_id is not None else "held"))
    return rows


def _whole_print_slot(store: Store, print_id: int, external_active: bool) -> str | None:
    """The one slot a print without a per-tray split can only have used, or None."""
    if external_active:
        return EXTERNAL
    candidates = [sl.slot for sl in store.list_slots()
                  if (sl.slot in AMS_SLOTS and (sl.loaded or sl.emptied_print_id == print_id))
                  or (sl.slot == EXTERNAL and sl.spool_id is not None)]
    return candidates[0] if len(candidates) == 1 else None


def _close(store: Store, p, outcome: str, progress: float, now: str,
           grams: dict[str, float] | None, estimated: bool) -> list[Action]:
    """Close an open print once: write its usage, or mark it needs_split when grams is None."""
    slot_spools = _slot_spools(store, p.id)
    runout = [sl.slot for sl in store.list_slots() if sl.emptied_print_id == p.id and sl.emptied_in_print]
    needs_split = grams is None
    rows = [] if needs_split else _usage_rows(slot_spools, grams, estimated)
    closed = store.close_print(p.id, outcome, progress, now, needs_split=needs_split,
                               review=bool(runout) or p.review, usages=rows, slot_spools=slot_spools)
    if not closed:
        return []
    actions = [Action("ask_runout", slot=slot) for slot in runout]
    if needs_split:
        actions.append(Action("ask_split", print_id=p.id))
    actions.append(Action("publish"))
    return actions


def on_print_status(store: Store, phase: str, task_name: str, progress: float,
                    total_g: float | None, by_slot: dict[str, float] | None,
                    external_active: bool, now: str) -> list[Action]:
    open_ = store.open_print()
    actions: list[Action] = []

    if phase == "idle" or (phase == "active" and open_ is not None and task_name
                           and task_name != open_.task_name):
        # we missed the end of the open print: never merge it into the next one, never guess
        if open_ is not None:
            actions += _close(store, open_, "unknown", open_.progress, now, None, False)
            open_ = None
        if phase == "idle":
            return actions

    if phase == "active":
        if open_ is None:
            name = task_name or "unnamed print"
            store.start_print(f"{name}|{now}", name, now)
        if by_slot:
            on_print_weight(store, by_slot)
        return actions
    if phase not in ("finished", "failed") or open_ is None:
        return actions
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
            only = _whole_print_slot(store, open_.id, external_active)
            if only is not None:
                grams = {only: float(total_g)}
    if grams is not None:
        grams = {k: v * factor for k, v in grams.items()}
    return actions + _close(store, open_, "failed" if failed else "finished", progress, now, grams, failed)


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
    p = store.get_print(print_id)
    if p is None:
        return []
    slot_spools = p.slot_spools or {sl.slot: sl.spool_id for sl in store.list_slots()}
    if store.record_split(print_id, _usage_rows(slot_spools, grams_by_slot, estimated=False)):
        return [Action("publish")]
    return []


def waiting_trays(store: Store) -> list[str]:
    """AMS trays holding a spool the app doesn't know yet (it asked which spool went in)."""
    return [s.slot for s in store.list_slots()
            if s.slot in AMS_SLOTS and s.loaded and s.spool_id is None]


def on_tag(store: Store, tag_id: str, now: float) -> list[Action]:
    """The owner tapped their phone on an NFC tag.

    While a "Link NFC tag" window is open the tag is linked to that spool. Otherwise a
    linked spool goes into the one tray waiting for it; with no tray or several trays
    waiting, the owner is shown the spool instead, so nothing is ever guessed.
    """
    linking = store.tag_link(now)
    if linking is not None:
        store.end_tag_link()
        owner = store.spool_by_tag(tag_id)
        if owner is not None and owner.id != linking:
            return [Action("tag_taken", spool_id=owner.id)]
        store.set_tag(linking, tag_id)
        return [Action("tag_linked", spool_id=linking)]

    sp = store.spool_by_tag(tag_id)
    if sp is None:
        return [Action("tag_unknown")]
    trays = waiting_trays(store)
    if sp.status == "archived" or not trays:
        return [Action("tag_open", spool_id=sp.id)]
    if len(trays) > 1:
        return [Action("tag_choose_tray", spool_id=sp.id)]
    return [Action("tag_assigned", slot=trays[0], spool_id=sp.id),
            *assign(store, trays[0], sp.id, apply_held=True)]
