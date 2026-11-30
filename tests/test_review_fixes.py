"""Regression tests for the whole-branch review findings (C1, I1-I5). I4 and I6 live in
test_web.py and test_ha.py."""
import pytest

from app.bambu import print_phase
from app.db import Store
from app.tracker import assign, on_print_status, on_tray, resolve_runout, split_print
from tests.helpers import kinds, tray


@pytest.fixture(autouse=True)
def store():
    global s
    s = Store(":memory:")
    return s


def spool_in(slot, remaining=1000.0, **kw):
    i = s.add_spool("X", "PETG", "#FFFFFF", remaining_g=remaining)
    if slot != "external":
        on_tray(s, slot, tray(material="PETG", color="#FFFFFF"), False)
    assign(s, slot, i)
    return i


def rem(i):
    return s.get_spool(i).remaining_g


def white(serial=None):
    return tray(serial=serial, material="PETG", color="#FFFFFF")


# -- C1: run-out, then a replacement while the tray flaps -----------------------

def test_tagged_replacement_after_runout_and_flapping_is_not_archived():
    a = s.add_spool("Bambu", "PETG", "#FFFFFF", serial="AAA", remaining_g=30)
    on_tray(s, "ams1_tray4", white("AAA"), False)
    on_print_status(s, "active", "x", 0, 100.0, {"ams1_tray4": 100.0}, False, "t0")
    on_tray(s, "ams1_tray4", tray(empty=True), True)
    on_tray(s, "ams1_tray4", white("BBB"), True)
    on_tray(s, "ams1_tray4", tray(empty=True), True)
    on_tray(s, "ams1_tray4", white("BBB"), True)
    acts = on_print_status(s, "finished", "x", 100, 100.0, None, False, "t1")
    assert "ask_runout" in kinds(acts)
    resolve_runout(s, "ams1_tray4", True)
    b = s.spool_by_serial("BBB")
    assert (b.remaining_g, b.status) == (1000.0, "tray")
    assert s.get_slot("ams1_tray4").spool_id == b.id
    assert (s.get_spool(a).remaining_g, s.get_spool(a).status) == (0, "archived")


def test_untagged_replacement_picked_mid_print_survives_flapping():
    a = spool_in("ams1_tray4")
    on_print_status(s, "active", "x", 0, 100.0, {"ams1_tray4": 100.0}, False, "t0")
    on_tray(s, "ams1_tray4", tray(empty=True), True)
    on_tray(s, "ams1_tray4", white(), True)
    c = s.add_spool("New", "PETG", "#FFFFFF"); assign(s, "ams1_tray4", c)   # owner answers mid-print
    on_tray(s, "ams1_tray4", tray(empty=True), True)
    on_tray(s, "ams1_tray4", white(), True)
    on_print_status(s, "finished", "x", 100, 100.0, None, False, "t1")
    resolve_runout(s, "ams1_tray4", True)
    assert rem(c) == 1000.0 and s.get_spool(c).status != "archived"
    assert s.get_spool(a).status == "archived"


def test_grams_of_a_print_whose_tray_emptied_go_to_the_emptied_spool():
    a = spool_in("ams1_tray4")
    on_print_status(s, "active", "x", 0, 100.0, {"ams1_tray4": 100.0}, False, "t0")
    on_tray(s, "ams1_tray4", tray(empty=True), True)
    b = s.add_spool("Bambu", "PETG", "#FFFFFF", serial="BBB")
    on_tray(s, "ams1_tray4", white("BBB"), True)
    on_print_status(s, "finished", "x", 100, 100.0, None, False, "t1")
    assert (rem(a), rem(b)) == (900.0, 1000.0)


# -- I1: an unanswered run-out question ----------------------------------------

def test_unanswered_runout_then_new_load_leaves_tray_unassigned_and_asks_once():
    a = spool_in("ams1_tray4")
    on_print_status(s, "active", "p1", 0, 10.0, {"ams1_tray4": 10.0}, False, "t0")
    on_tray(s, "ams1_tray4", tray(empty=True), True)
    on_print_status(s, "finished", "p1", 100, 10.0, None, False, "t1")   # question ignored
    acts = on_tray(s, "ams1_tray4", tray(material="PETG", color="#FF0000"), False)
    assert "ask_spool" in kinds(acts) and s.get_slot("ams1_tray4").spool_id is None
    on_print_status(s, "active", "p2", 0, 70.0, {"ams1_tray4": 70.0}, False, "t2")
    acts2 = on_print_status(s, "finished", "p2", 100, 70.0, None, False, "t3")
    assert rem(a) == 990.0 and [u.grams for u in s.held_usage("ams1_tray4")] == [70.0]
    assert "ask_runout" not in kinds(acts2)
    p2 = [p for p in s.list_prints() if p.task_name == "p2"][0]
    assert not p2.review
    resolve_runout(s, "ams1_tray4", True)                                # answered late
    assert s.get_spool(a).status == "archived"


# -- I2: a print left open must not swallow the next one ------------------------

def test_idle_status_is_its_own_phase():
    assert print_phase("idle") == "idle"


def test_idle_with_open_print_closes_it_and_next_print_is_separate():
    a = spool_in("ams1_tray1")
    on_print_status(s, "active", "first", 0, 10.0, {"ams1_tray1": 10.0}, False, "t0")
    acts = on_print_status(s, "idle", "first", 0, None, None, False, "t1")
    assert "ask_split" in kinds(acts)
    on_print_status(s, "active", "second", 0, 5.0, {"ams1_tray1": 5.0}, False, "t2")
    on_print_status(s, "finished", "second", 100, 5.0, None, False, "t3")
    by_name = {p.task_name: p for p in s.list_prints()}
    assert set(by_name) == {"first", "second"}
    assert by_name["first"].needs_split and by_name["first"].outcome == "unknown"
    assert rem(a) == 995.0


def test_new_task_name_while_a_print_is_open_closes_the_old_one():
    spool_in("ams1_tray1")
    on_print_status(s, "active", "first", 0, 10.0, {"ams1_tray1": 10.0}, False, "t0")
    on_print_status(s, "active", "second", 0, 5.0, {"ams1_tray1": 5.0}, False, "t2")
    assert s.open_print().task_name == "second"
    assert [p.task_name for p in s.list_prints() if p.needs_split] == ["first"]


# -- I3: a split typed in later -------------------------------------------------

def test_split_typed_later_uses_the_spool_that_was_there_at_print_time():
    x = spool_in("ams1_tray1"); spool_in("ams1_tray2")
    on_print_status(s, "active", "x", 0, None, None, False, "t0")
    on_print_status(s, "finished", "x", 100, 50.0, None, False, "t1")
    y = s.add_spool("Y", "PETG", "#FFFFFF"); assign(s, "ams1_tray1", y)
    split_print(s, s.list_prints()[0].id, {"ams1_tray1": 50.0})
    assert (rem(x), rem(y)) == (950.0, 1000.0)


def test_split_for_a_slot_empty_at_print_time_is_held():
    spool_in("ams1_tray1"); on_tray(s, "ams1_tray2", white(), False)
    on_print_status(s, "active", "x", 0, None, None, False, "t0")
    on_print_status(s, "finished", "x", 100, 50.0, None, False, "t1")
    y = s.add_spool("Y", "PETG", "#FFFFFF"); assign(s, "ams1_tray2", y)
    split_print(s, s.list_prints()[0].id, {"ams1_tray2": 15.0})
    assert rem(y) == 1000.0 and [u.grams for u in s.held_usage("ams1_tray2")] == [15.0]


# -- I5: the external spool is a candidate too ----------------------------------

def test_no_split_with_one_tray_and_an_assigned_external_spool_asks():
    x = spool_in("ams1_tray1"); spool_in("external")
    on_print_status(s, "active", "x", 0, None, None, False, "t0")
    acts = on_print_status(s, "finished", "x", 100, 80.0, None, False, "t1")
    assert rem(x) == 1000.0 and "ask_split" in kinds(acts)
