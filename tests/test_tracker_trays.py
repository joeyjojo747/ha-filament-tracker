import pytest

from app.db import Store
from app.tracker import assign, on_tray, pick_list, reconcile, resolve_runout
from tests.helpers import kinds, tray


@pytest.fixture
def s():
    return Store(":memory:")


def test_untagged_load_asks_and_stays_unassigned(s):
    acts = on_tray(s, "ams1_tray2", tray(), printing=False)
    assert [a.kind for a in acts] == ["ask_spool", "publish"]
    assert acts[0].slot == "ams1_tray2"
    assert s.get_slot("ams1_tray2").spool_id is None


def test_tagged_load_assigns_known_spool_silently(s):
    i = s.add_spool("Bambu", "PLA", "#ffffff", serial="ABC")
    acts = on_tray(s, "ams1_tray1", tray(serial="ABC"), printing=False)
    assert s.get_slot("ams1_tray1").spool_id == i and "ask_spool" not in kinds(acts)
    assert s.get_spool(i).status == "tray"


def test_unknown_tag_creates_spool_from_printer_data(s):
    on_tray(s, "ams1_tray1", tray(serial="NEW", material="PETG", color="#112233"), False)
    sp = s.spool_by_serial("NEW")
    assert (sp.brand, sp.material, sp.color_hex, sp.remaining_g) == ("Bambu", "PETG", "#112233", 1000.0)
    assert s.get_slot("ams1_tray1").spool_id == sp.id


def test_unload_when_idle_clears_silently_and_remembers(s):
    i = s.add_spool("eSun", "PLA", "#000"); assign(s, "ams1_tray3", i)
    acts = on_tray(s, "ams1_tray3", tray(empty=True), printing=False)
    slot = s.get_slot("ams1_tray3")
    assert (slot.spool_id, slot.last_spool_id) == (None, i)
    assert s.get_spool(i).status == "storage" and kinds(acts) == ["publish"]


def test_unload_while_printing_keeps_assignment_and_marks_runout_pending(s):
    i = s.add_spool("eSun", "PLA", "#000"); assign(s, "ams1_tray3", i)
    s.start_print("k", "x", "t0")                   # printing means a print is open
    on_tray(s, "ams1_tray3", tray(empty=True), printing=True)
    slot = s.get_slot("ams1_tray3")                 # asked after the print (Task 4)
    assert slot.spool_id == i and slot.emptied_in_print is True


def test_unavailable_is_not_an_unload(s):            # Review Focus 2
    i = s.add_spool("eSun", "PLA", "#000"); assign(s, "ams1_tray3", i)
    assert on_tray(s, "ams1_tray3", tray(available=False), False) == []
    assert s.get_slot("ams1_tray3").spool_id == i


def test_repeat_of_same_state_does_nothing(s):
    on_tray(s, "ams1_tray2", tray(), False)
    assert on_tray(s, "ams1_tray2", tray(), False) == []


def test_repeat_of_empty_does_nothing(s):
    on_tray(s, "ams1_tray2", tray(empty=True), False)
    assert on_tray(s, "ams1_tray2", tray(empty=True), False) == []


def test_pick_list_puts_last_spool_first(s):
    a = s.add_spool("A", "PETG", "#111"); b = s.add_spool("B", "PLA", "#000")
    assign(s, "ams1_tray2", a); on_tray(s, "ams1_tray2", tray(empty=True), False)
    on_tray(s, "ams1_tray2", tray(material="PLA", color="#000"), False)
    assert [x.id for x in pick_list(s, "ams1_tray2")][:2] == [a, b]


def test_pick_list_matches_colour_case_insensitively_and_skips_archived(s):
    other = s.add_spool("O", "PETG", "#FFFFFF")
    gone = s.add_spool("G", "PLA", "#f72323"); s.archive(gone)
    match = s.add_spool("M", "PLA", "#f72323")
    on_tray(s, "ams1_tray3", tray(material="PLA", color="#F72323"), False)
    assert [x.id for x in pick_list(s, "ams1_tray3")] == [match, other]


def test_two_loads_ask_per_slot_and_assigning_moves_a_spool(s):   # Review Focus 5
    a1 = on_tray(s, "ams1_tray1", tray(), False); a2 = on_tray(s, "ams1_tray2", tray(), False)
    assert (a1[0].slot, a2[0].slot) == ("ams1_tray1", "ams1_tray2")
    i = s.add_spool("A", "PLA", "#000"); assign(s, "ams1_tray1", i)
    assert s.get_slot("ams1_tray2").spool_id is None
    assign(s, "ams1_tray2", i)
    assert s.get_slot("ams1_tray1").spool_id is None and s.get_slot("ams1_tray2").spool_id == i


def test_assign_nothing_sends_previous_spool_to_storage(s):
    i = s.add_spool("A", "PLA", "#000"); assign(s, "ams1_tray1", i)
    assign(s, "ams1_tray1", None)
    assert s.get_slot("ams1_tray1").spool_id is None and s.get_spool(i).status == "storage"
    assert s.get_slot("ams1_tray1").last_spool_id == i


def test_swap_seen_without_an_empty_event_is_unload_then_load(s):
    a = s.add_spool("Bambu", "PLA", "#FFFFFF", serial="AAA")
    on_tray(s, "ams1_tray1", tray(serial="AAA"), False)
    acts = on_tray(s, "ams1_tray1", tray(material="PETG", color="#123456"), False)
    slot = s.get_slot("ams1_tray1")
    assert "ask_spool" in kinds(acts) and slot.spool_id is None and slot.last_spool_id == a
    assert s.get_spool(a).status == "storage"


def test_external_is_never_auto_cleared(s):
    i = s.add_spool("A", "PLA", "#FFFFFF"); assign(s, "external", i)
    assert on_tray(s, "external", tray(empty=True), False) == []
    on_tray(s, "external", tray(material="PETG", color="#000000"), False)
    slot = s.get_slot("external")
    assert slot.spool_id == i and (slot.material, slot.color_hex) == ("PETG", "#000000")


def test_runout_yes_zeroes_and_archives(s):
    i = s.add_spool("A", "PLA", "#000"); assign(s, "ams1_tray1", i)
    resolve_runout(s, "ams1_tray1", True)
    sp = s.get_spool(i); assert (sp.remaining_g, sp.status) == (0, "archived")
    assert s.get_slot("ams1_tray1").spool_id is None


def test_runout_targets_the_emptied_spool_not_a_replacement(s):
    old = s.add_spool("Old", "PLA", "#000"); new = s.add_spool("New", "PLA", "#000")
    assign(s, "ams1_tray1", old)
    s.start_print("k", "x", "t0")
    on_tray(s, "ams1_tray1", tray(empty=True), printing=True)
    on_tray(s, "ams1_tray1", tray(), printing=True)   # owner reloads mid-print
    assign(s, "ams1_tray1", new)
    resolve_runout(s, "ams1_tray1", True)
    assert s.get_spool(old).status == "archived" and s.get_spool(new).remaining_g == 1000.0
    slot = s.get_slot("ams1_tray1")
    assert slot.spool_id == new and slot.emptied_in_print is False


def test_runout_no_sends_spool_to_storage(s):
    i = s.add_spool("A", "PLA", "#000"); assign(s, "ams1_tray1", i)
    on_tray(s, "ams1_tray1", tray(empty=True), printing=True)
    resolve_runout(s, "ams1_tray1", False)
    sp = s.get_spool(i); slot = s.get_slot("ams1_tray1")
    assert (sp.status, sp.remaining_g) == ("storage", 1000.0)
    assert slot.spool_id is None and slot.emptied_in_print is False


def test_reconcile_runs_every_slot(s):
    trays = {"ams1_tray1": tray(), "ams1_tray2": tray(empty=True), "ams1_tray3": tray(),
             "ams1_tray4": tray(available=False), "external": tray()}
    acts = reconcile(s, trays, printing=False)
    assert sorted(a.slot for a in acts if a.kind == "ask_spool") == ["ams1_tray1", "ams1_tray3"]


# -- new Bambu spools start at the AMS estimate (owner decision 2026-11-30) ------

def test_new_bambu_spool_starts_at_the_ams_remaining_percent():
    st = Store(":memory:")
    on_tray(st, "ams1_tray1", tray(serial="S1", material="PETG", remain_pct=95, label_g=1000), False)
    sp = st.spool_by_serial("S1")
    assert (sp.start_g, sp.remaining_g) == (1000.0, 950.0)


def test_new_bambu_spool_without_an_estimate_starts_full():
    st = Store(":memory:")
    on_tray(st, "ams1_tray1", tray(serial="S1", material="PETG"), False)
    sp = st.spool_by_serial("S1")
    assert (sp.start_g, sp.remaining_g) == (1000.0, 1000.0)


def test_known_bambu_spool_is_never_reset_from_the_ams():
    st = Store(":memory:")
    on_tray(st, "ams1_tray1", tray(serial="S1", material="PETG", remain_pct=95, label_g=1000), False)
    sp = st.spool_by_serial("S1")
    st.set_remaining(sp.id, 900)
    on_tray(st, "ams1_tray1", tray(empty=True), False)
    on_tray(st, "ams1_tray2", tray(serial="S1", material="PETG", remain_pct=40, label_g=1000), False)
    assert st.get_spool(sp.id).remaining_g == 900.0
