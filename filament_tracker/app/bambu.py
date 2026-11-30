"""Pure parsers: Home Assistant state objects from ha-bambulab -> plain values.

Attribute names come from the live captures in tests/fixtures (see its README),
not from documentation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

_UNAVAILABLE = {"unavailable", "unknown", "", None}
_TRAY_KEY = re.compile(r"^AMS (\d+) Tray (\d+)$", re.IGNORECASE)
_EXTERNAL_KEY = re.compile(r"^External Spool$", re.IGNORECASE)


@dataclass(frozen=True)
class TrayState:
    available: bool
    empty: bool
    serial: str | None
    material: str
    color_hex: str
    name: str
    active: bool = False


def _serial(attrs: dict) -> str | None:
    # tray_uuid is the spool's serial (same for both RFID chips); all zeros = no tag
    raw = str(attrs.get("tray_uuid") or "").strip()
    if not raw or set(raw) == {"0"}:
        return None
    return raw


def _color(raw: object) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    if not s.startswith("#"):
        s = "#" + s
    if len(s) == 9:  # #RRGGBBAA -> #RRGGBB
        s = s[:7]
    return s.upper()


def parse_tray(state: dict) -> TrayState:
    value = state.get("state")
    attrs = state.get("attributes") or {}
    if value in _UNAVAILABLE:
        return TrayState(available=False, empty=False, serial=None, material="", color_hex="", name="")
    empty = bool(attrs.get("empty", False))
    return TrayState(
        available=True,
        empty=empty,
        serial=None if empty else _serial(attrs),
        material="" if empty else str(attrs.get("type") or ""),
        color_hex="" if empty else _color(attrs.get("color")),
        name="" if empty else str(attrs.get("name") or value or ""),
        active=bool(attrs.get("active", False)),
    )


def _number(raw: object) -> float | None:
    try:
        return float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def parse_tray_weights(state: dict) -> tuple[float | None, dict[str, float] | None]:
    total = _number(state.get("state"))
    if total is None:
        return None, None
    by_slot: dict[str, float] = {}
    for key, raw in (state.get("attributes") or {}).items():
        m = _TRAY_KEY.match(str(key))
        grams = _number(raw)
        if grams is None:
            continue
        if m:
            by_slot[f"ams{int(m.group(1))}_tray{int(m.group(2))}"] = grams
        elif _EXTERNAL_KEY.match(str(key)):
            by_slot["external"] = grams
    return total, (by_slot or None)


_ACTIVE = {"prepare", "running", "pause"}


def print_phase(status: str) -> Literal["active", "finished", "failed", "idle", "other"]:
    s = (status or "").strip().lower()
    if s in _ACTIVE:
        return "active"
    if s == "finish":
        return "finished"
    if s == "failed":
        return "failed"
    if s == "idle":
        return "idle"  # the printer is between jobs; an open print here was missed
    return "other"
