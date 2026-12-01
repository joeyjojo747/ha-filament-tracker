"""SQLite store. All SQL lives here. Pure: no Home Assistant imports."""
from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass, fields

SLOTS = ("ams1_tray1", "ams1_tray2", "ams1_tray3", "ams1_tray4", "external")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS spools (
    id INTEGER PRIMARY KEY,
    brand TEXT NOT NULL,
    material TEXT NOT NULL,
    color_hex TEXT NOT NULL,
    serial TEXT UNIQUE,
    start_g REAL NOT NULL,
    remaining_g REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'storage',
    overdrawn INTEGER NOT NULL DEFAULT 0,
    nfc_tag TEXT
);
CREATE TABLE IF NOT EXISTS slots (
    slot TEXT PRIMARY KEY,
    spool_id INTEGER REFERENCES spools(id),
    last_spool_id INTEGER REFERENCES spools(id),
    loaded INTEGER,
    serial TEXT,
    material TEXT NOT NULL DEFAULT '',
    color_hex TEXT NOT NULL DEFAULT '',
    emptied_in_print INTEGER NOT NULL DEFAULT 0,
    emptied_print_id INTEGER
);
CREATE TABLE IF NOT EXISTS prints (
    id INTEGER PRIMARY KEY,
    job_key TEXT NOT NULL UNIQUE,
    task_name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    outcome TEXT,
    progress REAL NOT NULL DEFAULT 0,
    needs_split INTEGER NOT NULL DEFAULT 0,
    review INTEGER NOT NULL DEFAULT 0,
    split_json TEXT,
    slots_json TEXT
);
CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY,
    print_id INTEGER NOT NULL REFERENCES prints(id),
    slot TEXT NOT NULL,
    spool_id INTEGER REFERENCES spools(id),
    grams REAL NOT NULL,
    estimated INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL
);
"""

SCHEMA_VERSION = 1
TAG_LINK_SECONDS = 60  # after "Link NFC tag", the next scan within this long is linked


def _migrate(db: sqlite3.Connection) -> None:
    """Bring an older database up to SCHEMA_VERSION. Caller holds the transaction."""
    cols = {r["name"] for r in db.execute("PRAGMA table_info(spools)")}
    if "nfc_tag" not in cols:  # before 0.4.0
        db.execute("ALTER TABLE spools ADD COLUMN nfc_tag TEXT")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS spools_nfc_tag ON spools(nfc_tag)")
    db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


@dataclass
class Spool:
    id: int
    brand: str
    material: str
    color_hex: str
    serial: str | None
    start_g: float
    remaining_g: float
    status: str
    overdrawn: bool
    nfc_tag: str | None = None


@dataclass
class Slot:
    slot: str
    spool_id: int | None
    last_spool_id: int | None
    loaded: bool | None  # None = never seen
    serial: str | None
    material: str
    color_hex: str
    emptied_in_print: bool  # a run-out question is waiting for this slot
    emptied_print_id: int | None = None  # the print during which it emptied


@dataclass
class Print:
    id: int
    job_key: str
    task_name: str
    started_at: str
    ended_at: str | None
    outcome: str | None
    progress: float
    needs_split: bool
    review: bool
    split: dict | None = None  # first per-tray split seen while printing
    slot_spools: dict | None = None  # slot -> spool id (or None) when the print closed


@dataclass
class Usage:
    id: int
    print_id: int
    slot: str
    spool_id: int | None
    grams: float
    estimated: bool
    state: str


def _row(cls, row):
    if row is None:
        return None
    vals = {}
    for f in fields(cls):
        if f.name == "split":
            vals["split"] = json.loads(row["split_json"]) if row["split_json"] else None
            continue
        if f.name == "slot_spools":
            vals["slot_spools"] = json.loads(row["slots_json"]) if row["slots_json"] else None
            continue
        v = row[f.name]
        if f.type in ("bool", "bool | None") and v is not None:
            v = bool(v)
        vals[f.name] = v
    return cls(**vals)


class Store:
    def __init__(self, path: str):
        self._lock = threading.RLock()
        self._tag_link: tuple[int, float] | None = None  # (spool id, monotonic deadline), in memory only
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)
            _migrate(self._db)
            self._db.executemany(
                "INSERT OR IGNORE INTO slots (slot) VALUES (?)", [(s,) for s in SLOTS])

    # -- helpers -------------------------------------------------------------
    def _one(self, sql, args=()):
        with self._lock:
            return self._db.execute(sql, args).fetchone()

    def _all(self, sql, args=()):
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _write(self, sql, args=()) -> int:
        with self._lock, self._db:
            return self._db.execute(sql, args).lastrowid

    # -- spools --------------------------------------------------------------
    def add_spool(self, brand, material, color_hex, start_g=1000.0, remaining_g=None, serial=None) -> int:
        remaining = start_g if remaining_g is None else max(0.0, float(remaining_g))
        return self._write(
            "INSERT INTO spools (brand, material, color_hex, serial, start_g, remaining_g) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (brand, material, color_hex, serial or None, float(start_g), float(remaining)))

    def get_spool(self, id) -> Spool:
        return _row(Spool, self._one("SELECT * FROM spools WHERE id = ?", (id,)))

    def list_spools(self, include_archived=False) -> list[Spool]:
        sql = "SELECT * FROM spools"
        if not include_archived:
            sql += " WHERE status != 'archived'"
        return [_row(Spool, r) for r in self._all(sql + " ORDER BY id")]

    def spool_by_serial(self, serial) -> Spool | None:
        if not serial:
            return None
        return _row(Spool, self._one("SELECT * FROM spools WHERE serial = ?", (serial,)))

    def spool_by_tag(self, tag) -> Spool | None:
        if not tag:
            return None
        return _row(Spool, self._one("SELECT * FROM spools WHERE nfc_tag = ?", (tag,)))

    def set_tag(self, spool_id, tag):
        """Link an NFC tag id to a spool (None unlinks). A tag already on another spool raises IntegrityError."""
        self._write("UPDATE spools SET nfc_tag = ? WHERE id = ?", (tag or None, spool_id))

    def begin_tag_link(self, spool_id, now: float):
        with self._lock:
            self._tag_link = (spool_id, now + TAG_LINK_SECONDS)

    def tag_link(self, now: float) -> int | None:
        """The spool waiting for its tag to be scanned, while the link window is open."""
        with self._lock:
            if self._tag_link and now <= self._tag_link[1]:
                return self._tag_link[0]
            return None

    def end_tag_link(self):
        with self._lock:
            self._tag_link = None

    def set_remaining(self, spool_id, grams):
        """A correction by hand: clamps at 0 and clears the overdrawn flag."""
        self._write("UPDATE spools SET remaining_g = ?, overdrawn = 0 WHERE id = ?",
                    (max(0.0, float(grams)), spool_id))

    def archive(self, spool_id):
        self._write("UPDATE spools SET status = 'archived' WHERE id = ?", (spool_id,))

    _SPOOL_FIELDS = {"brand", "material", "color_hex", "serial", "start_g", "remaining_g", "status", "overdrawn"}

    def update_spool(self, id, **fields_):
        bad = set(fields_) - self._SPOOL_FIELDS
        if bad:
            raise ValueError(f"unknown spool fields: {sorted(bad)}")
        if not fields_:
            return
        if "remaining_g" in fields_:
            fields_["remaining_g"] = max(0.0, float(fields_["remaining_g"]))
        cols = ", ".join(f"{k} = ?" for k in fields_)
        self._write(f"UPDATE spools SET {cols} WHERE id = ?", (*fields_.values(), id))

    def known_values(self, field) -> list[str]:
        """Brands or materials already in use (archived spools too), one per spelling ignoring case.

        Materials also include what the printer reports in its trays.
        """
        if field not in ("brand", "material"):
            raise ValueError(f"no value list for {field!r}")
        rows = self._all(f"SELECT {field} AS v FROM spools ORDER BY id")
        if field == "material":
            rows += self._all("SELECT material AS v FROM slots ORDER BY slot")
        seen: dict[str, str] = {}
        for r in rows:
            v = (r["v"] or "").strip()
            if v:
                seen.setdefault(v.casefold(), v)
        return sorted(seen.values(), key=str.casefold)

    def canonical(self, field, value) -> str:
        """The existing spelling of a brand or material typed in another case, else the value as typed."""
        value = (value or "").strip()
        for known in self.known_values(field):
            if known.casefold() == value.casefold():
                return known
        return value

    def adjust_remaining(self, spool_id, delta_g):
        """Subtract delta_g (may be negative to give grams back); clamps at 0."""
        with self._lock, self._db:
            self._adjust(spool_id, delta_g)

    def _adjust(self, spool_id, delta_g):
        # caller holds the lock and the transaction
        row = self._db.execute("SELECT remaining_g FROM spools WHERE id = ?", (spool_id,)).fetchone()
        new = row["remaining_g"] - float(delta_g)
        if new < 0:
            self._db.execute("UPDATE spools SET remaining_g = 0, overdrawn = 1 WHERE id = ?", (spool_id,))
        else:
            self._db.execute("UPDATE spools SET remaining_g = ? WHERE id = ?", (new, spool_id))

    def _insert_usage(self, print_id, slot, spool_id, grams, estimated, state) -> int:
        # caller holds the lock and the transaction
        if state not in ("applied", "held"):
            raise ValueError(state)
        uid = self._db.execute(
            "INSERT INTO usage (print_id, slot, spool_id, grams, estimated, state) VALUES (?, ?, ?, ?, ?, ?)",
            (print_id, slot, spool_id, float(grams), int(bool(estimated)), state)).lastrowid
        if state == "applied" and spool_id is not None:
            self._adjust(spool_id, grams)
        return uid

    # -- slots ---------------------------------------------------------------
    def get_slot(self, slot) -> Slot:
        return _row(Slot, self._one("SELECT * FROM slots WHERE slot = ?", (slot,)))

    def list_slots(self) -> list[Slot]:
        order = {s: i for i, s in enumerate(SLOTS)}
        return sorted((_row(Slot, r) for r in self._all("SELECT * FROM slots")), key=lambda s: order[s.slot])

    def save_slot(self, slot: Slot):
        self._write(
            "UPDATE slots SET spool_id = ?, last_spool_id = ?, loaded = ?, serial = ?, material = ?, "
            "color_hex = ?, emptied_in_print = ?, emptied_print_id = ? WHERE slot = ?",
            (slot.spool_id, slot.last_spool_id, None if slot.loaded is None else int(slot.loaded),
             slot.serial, slot.material or "", slot.color_hex or "", int(bool(slot.emptied_in_print)),
             slot.emptied_print_id, slot.slot))

    # -- prints --------------------------------------------------------------
    def open_print(self) -> Print | None:
        return _row(Print, self._one("SELECT * FROM prints WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1"))

    def start_print(self, job_key, task_name, started_at) -> int:
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR IGNORE INTO prints (job_key, task_name, started_at) VALUES (?, ?, ?)",
                (job_key, task_name, started_at))
            return self._db.execute("SELECT id FROM prints WHERE job_key = ?", (job_key,)).fetchone()["id"]

    def set_progress(self, print_id, progress):
        self._write("UPDATE prints SET progress = ? WHERE id = ?", (float(progress), print_id))

    def close_print(self, print_id, outcome, progress, ended_at, needs_split=False, review=False,
                    usages=(), slot_spools=None) -> bool:
        """Close an open print and write its usage in one transaction.

        usages: (slot, spool_id, grams, estimated, state) tuples. Returns False, and
        writes nothing, if the print was already closed (each print counts once).
        """
        with self._lock, self._db:
            cur = self._db.execute(
                "UPDATE prints SET outcome = ?, progress = ?, ended_at = ?, needs_split = ?, review = ?, "
                "slots_json = ? WHERE id = ? AND ended_at IS NULL",
                (outcome, float(progress or 0), ended_at, int(needs_split), int(review),
                 None if slot_spools is None else json.dumps(slot_spools), print_id))
            if cur.rowcount == 0:
                return False
            for slot, spool_id, grams, estimated, state in usages:
                self._insert_usage(print_id, slot, spool_id, grams, estimated, state)
            return True

    def record_split(self, print_id, usages) -> bool:
        """Write usage for a print that needs splitting and clear the flag, once."""
        with self._lock, self._db:
            cur = self._db.execute(
                "UPDATE prints SET needs_split = 0 WHERE id = ? AND needs_split = 1", (print_id,))
            if cur.rowcount == 0:
                return False
            for slot, spool_id, grams, estimated, state in usages:
                self._insert_usage(print_id, slot, spool_id, grams, estimated, state)
            return True

    def note_split(self, print_id, by_slot: dict) -> str:
        """Remember the first per-tray split seen for a print.

        Returns "new" (stored), "same" (matches the stored one) or "changed" (differs; kept the first).
        """
        with self._lock, self._db:
            row = self._db.execute("SELECT split_json FROM prints WHERE id = ?", (print_id,)).fetchone()
            if row is None:
                return "same"
            if not row["split_json"]:
                self._db.execute("UPDATE prints SET split_json = ? WHERE id = ?",
                                 (json.dumps(by_slot, sort_keys=True), print_id))
                return "new"
            first = json.loads(row["split_json"])
            same = set(first) == set(by_slot) and all(abs(first[k] - by_slot[k]) < 0.5 for k in first)
            return "same" if same else "changed"

    def get_print(self, print_id) -> Print | None:
        return _row(Print, self._one("SELECT * FROM prints WHERE id = ?", (print_id,)))

    def set_print_flags(self, print_id, **flags):
        bad = set(flags) - {"needs_split", "review"}
        if bad:
            raise ValueError(f"unknown print flags: {sorted(bad)}")
        for k, v in flags.items():
            self._write(f"UPDATE prints SET {k} = ? WHERE id = ?", (int(bool(v)), print_id))

    def list_prints(self, limit=50) -> list[Print]:
        return [_row(Print, r) for r in self._all("SELECT * FROM prints ORDER BY id DESC LIMIT ?", (limit,))]

    # -- usage ---------------------------------------------------------------
    def add_usage(self, print_id, slot, spool_id, grams, estimated, state) -> int:
        with self._lock, self._db:
            return self._insert_usage(print_id, slot, spool_id, grams, estimated, state)

    def usage_for_print(self, print_id) -> list[Usage]:
        return [_row(Usage, r) for r in self._all("SELECT * FROM usage WHERE print_id = ? ORDER BY id", (print_id,))]

    def get_usage(self, usage_id) -> Usage | None:
        return _row(Usage, self._one("SELECT * FROM usage WHERE id = ?", (usage_id,)))

    def held_usage(self, slot=None) -> list[Usage]:
        sql, args = "SELECT * FROM usage WHERE state = 'held'", ()
        if slot is not None:
            sql, args = sql + " AND slot = ?", (slot,)
        return [_row(Usage, r) for r in self._all(sql + " ORDER BY id", args)]

    def apply_usage(self, usage_id, spool_id):
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT grams FROM usage WHERE id = ? AND state = 'held'", (usage_id,)).fetchone()
            if row is None:
                return
            self._db.execute("UPDATE usage SET spool_id = ?, state = 'applied' WHERE id = ?", (spool_id, usage_id))
            self._adjust(spool_id, row["grams"])

    def set_usage_grams(self, usage_id, grams):
        """Edit a usage record; an applied one moves its spool by the difference."""
        with self._lock, self._db:
            row = self._db.execute("SELECT * FROM usage WHERE id = ?", (usage_id,)).fetchone()
            if row is None:
                return
            grams = max(0.0, float(grams))
            self._db.execute("UPDATE usage SET grams = ?, estimated = 0 WHERE id = ?", (grams, usage_id))
            if row["state"] == "applied" and row["spool_id"] is not None:
                self._adjust(row["spool_id"], grams - row["grams"])
