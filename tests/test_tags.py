"""NFC tags on spools: store, link window and the pure on_tag rules."""
import sqlite3

import pytest

from app.db import Store
from app.tracker import assign, on_print_status, on_tag, on_tray
from tests.helpers import kinds, tray

T1, T2, T3 = "ams1_tray1", "ams1_tray2", "ams1_tray3"


@pytest.fixture
def s():
    return Store(":memory:")


# -- store -----------------------------------------------------------------
def test_new_spool_has_no_tag(s):
    assert s.get_spool(s.add_spool("A", "PLA", "#000")).nfc_tag is None


def test_tag_links_and_finds_spool(s):
    i = s.add_spool("A", "PLA", "#000")
    s.set_tag(i, "abc")
    assert s.get_spool(i).nfc_tag == "abc" and s.spool_by_tag("abc").id == i
    assert s.spool_by_tag("other") is None and s.spool_by_tag("") is None


def test_unlink_tag(s):
    i = s.add_spool("A", "PLA", "#000"); s.set_tag(i, "abc"); s.set_tag(i, None)
    assert s.get_spool(i).nfc_tag is None and s.spool_by_tag("abc") is None


def test_a_tag_belongs_to_one_spool(s):
    a, b = s.add_spool("A", "PLA", "#000"), s.add_spool("B", "PLA", "#000")
    s.set_tag(a, "abc")
    with pytest.raises(sqlite3.IntegrityError):
        s.set_tag(b, "abc")


def test_archived_spool_keeps_its_tag(s):
    i = s.add_spool("A", "PLA", "#000"); s.set_tag(i, "abc"); s.archive(i)
    assert s.spool_by_tag("abc").id == i


def test_old_database_gains_tag_column(tmp_path):
    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    db.executescript("""CREATE TABLE spools (id INTEGER PRIMARY KEY, brand TEXT NOT NULL, material TEXT NOT NULL,
        color_hex TEXT NOT NULL, serial TEXT UNIQUE, start_g REAL NOT NULL, remaining_g REAL NOT NULL,
        status TEXT NOT NULL DEFAULT 'storage', overdrawn INTEGER NOT NULL DEFAULT 0);
        INSERT INTO spools (brand, material, color_hex, start_g, remaining_g) VALUES ('Old', 'PLA', '#111', 1000, 400);""")
    db.commit(); db.close()
    s = Store(path)
    sp = s.list_spools()[0]
    assert (sp.brand, sp.remaining_g, sp.nfc_tag) == ("Old", 400, None)
    s.set_tag(sp.id, "abc")
    assert Store(path).spool_by_tag("abc").id == sp.id  # reopening is safe


def test_link_window_lasts_60_seconds(s):
    i = s.add_spool("A", "PLA", "#000")
    s.begin_tag_link(i, now=100.0)
    assert s.tag_link(now=159.0) == i
    assert s.tag_link(now=161.0) is None


def test_link_window_ends(s):
    i = s.add_spool("A", "PLA", "#000")
    s.begin_tag_link(i, now=100.0); s.end_tag_link()
    assert s.tag_link(now=101.0) is None


# -- on_tag ----------------------------------------------------------------
def tagged(s, tag="abc", brand="Sid"):
    i = s.add_spool(brand, "PETG", "#222222"); s.set_tag(i, tag)
    return i


def waiting(s, slot):
    on_tray(s, slot, tray(material="PETG", color="#222222"), False)  # untagged spool loaded, nothing assigned


def test_scan_during_link_window_links_the_tag(s):
    i = s.add_spool("A", "PLA", "#000")
    s.begin_tag_link(i, now=0.0)
    acts = on_tag(s, "abc", now=10.0)
    assert kinds(acts) == ["tag_linked"] and acts[0].spool_id == i
    assert s.spool_by_tag("abc").id == i and s.tag_link(now=11.0) is None


def test_link_window_never_assigns_a_tray(s):
    waiting(s, T3)
    i = s.add_spool("A", "PLA", "#000"); s.begin_tag_link(i, now=0.0)
    on_tag(s, "abc", now=1.0)
    assert s.get_slot(T3).spool_id is None


def test_linking_a_tag_already_on_another_spool_does_not_move_it(s):
    other = tagged(s, "abc")
    i = s.add_spool("A", "PLA", "#000"); s.begin_tag_link(i, now=0.0)
    acts = on_tag(s, "abc", now=1.0)
    assert kinds(acts) == ["tag_taken"] and acts[0].spool_id == other
    assert s.spool_by_tag("abc").id == other and s.get_spool(i).nfc_tag is None
    assert s.tag_link(now=2.0) is None


def test_relinking_the_same_spool_is_fine(s):
    i = tagged(s, "abc"); s.begin_tag_link(i, now=0.0)
    assert kinds(on_tag(s, "abc", now=1.0)) == ["tag_linked"]


def test_expired_link_window_is_an_ordinary_scan(s):
    i = s.add_spool("A", "PLA", "#000"); s.begin_tag_link(i, now=0.0)
    assert kinds(on_tag(s, "abc", now=61.0)) == ["tag_unknown"]
    assert s.get_spool(i).nfc_tag is None


def test_unknown_tag(s):
    assert kinds(on_tag(s, "nope", now=0.0)) == ["tag_unknown"]


def test_scan_assigns_the_one_waiting_tray(s):
    i = tagged(s); waiting(s, T3)
    acts = on_tag(s, "abc", now=0.0)
    assert kinds(acts) == ["tag_assigned", "publish"]
    assert acts[0].slot == T3 and acts[0].spool_id == i
    assert s.get_slot(T3).spool_id == i and s.get_spool(i).status == "tray"


def test_scan_applies_grams_held_for_that_tray(s):
    waiting(s, T3)
    on_print_status(s, "active", "job", 0, None, None, False, "t0")
    on_print_status(s, "finished", "job", 100, 5.0, {T3: 5.0}, False, "t1")
    assert s.held_usage(T3)
    i = tagged(s)
    on_tag(s, "abc", now=0.0)
    assert not s.held_usage(T3) and s.get_spool(i).remaining_g == 995


def test_two_waiting_trays_ask_instead_of_guessing(s):
    i = tagged(s); waiting(s, T2); waiting(s, T3)
    acts = on_tag(s, "abc", now=0.0)
    assert kinds(acts) == ["tag_choose_tray"] and acts[0].spool_id == i
    assert s.get_slot(T2).spool_id is None and s.get_slot(T3).spool_id is None


def test_no_waiting_tray_opens_the_spool(s):
    i = tagged(s)
    acts = on_tag(s, "abc", now=0.0)
    assert kinds(acts) == ["tag_open"] and acts[0].spool_id == i


def test_assigned_and_empty_trays_are_not_waiting(s):
    i = tagged(s); waiting(s, T1)
    assign(s, T1, s.add_spool("B", "PLA", "#000"))
    on_tray(s, T2, tray(empty=True), False)
    assert kinds(on_tag(s, "abc", now=0.0)) == ["tag_open"]


def test_external_spool_is_never_assigned_by_a_scan(s):
    tagged(s)
    on_tray(s, "external", tray(material="PETG"), False)
    assert kinds(on_tag(s, "abc", now=0.0)) == ["tag_open"]
    assert s.get_slot("external").spool_id is None


def test_archived_spool_is_never_assigned_by_a_scan(s):
    i = tagged(s); s.archive(i); waiting(s, T3)
    assert kinds(on_tag(s, "abc", now=0.0)) == ["tag_open"]
    assert s.get_slot(T3).spool_id is None


def test_waiting_trays_lists_only_ams_trays_with_an_unknown_spool(s):
    from app.tracker import waiting_trays
    waiting(s, T2); waiting(s, T3); assign(s, T3, s.add_spool("B", "PLA", "#000"))
    assert waiting_trays(s) == [T2]
