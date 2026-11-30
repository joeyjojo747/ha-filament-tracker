import pytest

from app.db import Store
from app.tracker import assign, on_print_status, on_print_weight, on_tray, split_print
from tests.helpers import kinds, tray


@pytest.fixture(autouse=True)
def store():
    global s
    s = Store(":memory:")
    return s


def spool_in(slot, remaining=1000.0):
    i = s.add_spool("X", "PLA", "#000000", remaining_g=remaining)
    if slot != "external":
        on_tray(s, slot, tray(), False)
    assign(s, slot, i)
    return i


def rem(i):
    return s.get_spool(i).remaining_g


def usages():
    return [u for p in s.list_prints() for u in s.usage_for_print(p.id)]


def start():
    on_print_status(s, "active", "bracket_v3", 0, None, None, False, "t0")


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


def test_no_split_with_one_assigned_and_one_unassigned_loaded_tray_is_not_guessed():
    a = spool_in("ams1_tray1"); on_tray(s, "ams1_tray2", tray(), False); start()
    acts = on_print_status(s, "finished", "x", 100, 50.0, None, False, "t1")
    assert rem(a) == 1000.0 and "ask_split" in kinds(acts)


@pytest.mark.parametrize("total", [0.0, None])               # Review Focus 3
def test_zero_or_missing_weight_is_needs_split(total):
    a = spool_in("ams1_tray1"); start()
    acts = on_print_status(s, "finished", "x", 100, total, None, False, "t1")
    assert rem(a) == 1000.0 and s.list_prints()[0].needs_split and "ask_split" in kinds(acts)


def test_unassigned_tray_usage_is_held_then_applied_on_assign():
    on_tray(s, "ams1_tray4", tray(), False); start()
    on_print_status(s, "finished", "bracket_v3", 100, 42.0, {"ams1_tray4": 42.0}, False, "t1")
    assert s.held_usage("ams1_tray4")[0].grams == 42.0
    i = s.add_spool("A", "PETG", "#888"); assign(s, "ams1_tray4", i, apply_held=True)
    assert rem(i) == 958.0 and s.held_usage("ams1_tray4") == []


def test_assign_without_apply_held_leaves_usage_held():
    on_tray(s, "ams1_tray4", tray(), False); start()
    on_print_status(s, "finished", "x", 100, 42.0, {"ams1_tray4": 42.0}, False, "t1")
    i = s.add_spool("A", "PETG", "#888"); assign(s, "ams1_tray4", i)
    assert rem(i) == 1000.0 and len(s.held_usage("ams1_tray4")) == 1


def test_counted_once_across_restart():                      # Review Focus 1
    a = spool_in("ams1_tray1"); start()
    start()                                                  # replayed 'active' after restart
    for _ in range(2):                                       # replayed 'finished'
        on_print_status(s, "finished", "x", 100, 10.0, {"ams1_tray1": 10.0}, False, "t1")
    assert rem(a) == 990.0 and len(s.list_prints()) == 1


def test_finish_without_an_open_print_does_nothing():
    a = spool_in("ams1_tray1")
    assert on_print_status(s, "finished", "x", 100, 10.0, {"ams1_tray1": 10.0}, False, "t1") == []
    assert rem(a) == 1000.0 and s.list_prints() == []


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
    assert [a_.slot for a_ in acts if a_.kind == "ask_runout"] == ["ams1_tray1"]
    assert rem(a) == 990.0


def test_split_print_applies_and_clears_flag():
    a = spool_in("ams1_tray1"); b = spool_in("ams1_tray2"); start()
    on_print_status(s, "finished", "x", 100, 50.0, None, False, "t1")
    split_print(s, s.list_prints()[0].id, {"ams1_tray1": 35.0, "ams1_tray2": 15.0})
    assert (rem(a), rem(b)) == (965.0, 985.0) and not s.list_prints()[0].needs_split


def test_split_print_twice_counts_once():
    a = spool_in("ams1_tray1"); spool_in("ams1_tray2"); start()
    on_print_status(s, "finished", "x", 100, 50.0, None, False, "t1")
    pid = s.list_prints()[0].id
    split_print(s, pid, {"ams1_tray1": 35.0})
    split_print(s, pid, {"ams1_tray1": 35.0})
    assert rem(a) == 965.0


def test_split_print_to_unassigned_slot_is_held():
    spool_in("ams1_tray1"); on_tray(s, "ams1_tray2", tray(), False); start()
    on_print_status(s, "finished", "x", 100, 50.0, None, False, "t1")
    split_print(s, s.list_prints()[0].id, {"ams1_tray1": 35.0, "ams1_tray2": 15.0})
    assert [u.grams for u in s.held_usage("ams1_tray2")] == [15.0]


def test_split_seen_during_print_is_used_when_end_reading_has_none():
    # live: the split attribute appears for ~6 s at print start, then vanishes
    spool_in("ams1_tray1"); d = spool_in("ams1_tray4"); start()
    on_print_weight(s, {"ams1_tray4": 263.67})
    on_print_status(s, "finished", "x", 100, 263.67, None, False, "t1")
    assert rem(d) == 1000.0 - 263.67 and not s.list_prints()[0].needs_split


def test_split_given_with_active_status_is_remembered():
    d = spool_in("ams1_tray4"); spool_in("ams1_tray1")
    on_print_status(s, "active", "x", 0, 263.67, {"ams1_tray4": 263.67}, False, "t0")
    on_print_status(s, "finished", "x", 100, None, None, False, "t1")
    assert rem(d) == 1000.0 - 263.67


def test_split_that_changes_mid_print_keeps_first_and_flags_review():
    # live: tray 4 ran out at 17:08 and the split switched to "External Spool"
    d = spool_in("ams1_tray4"); e = spool_in("external"); start()
    on_print_weight(s, {"ams1_tray4": 263.67})
    on_print_weight(s, {"external": 263.67})
    on_print_status(s, "finished", "x", 100, 263.67, {"external": 263.67}, False, "t1")
    assert (rem(d), rem(e)) == (1000.0 - 263.67, 1000.0) and s.list_prints()[0].review


def test_print_weight_without_open_print_does_nothing():
    assert on_print_weight(s, {"ams1_tray4": 10.0}) == []
