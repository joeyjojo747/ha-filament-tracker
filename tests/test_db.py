from app.db import Store


def test_five_slots_exist_on_open():
    assert [s.slot for s in Store(":memory:").list_slots()] == [
        "ams1_tray1", "ams1_tray2", "ams1_tray3", "ams1_tray4", "external"]


def test_new_spool_defaults():
    s = Store(":memory:"); sp = s.get_spool(s.add_spool("eSun", "PLA+", "#000000"))
    assert (sp.start_g, sp.remaining_g, sp.status) == (1000.0, 1000.0, "storage")


def test_part_used_spool():
    s = Store(":memory:")
    assert s.get_spool(s.add_spool("X", "PETG", "#888888", remaining_g=412)).remaining_g == 412


def test_set_remaining_clamps_at_zero():
    s = Store(":memory:"); i = s.add_spool("X", "PLA", "#fff"); s.set_remaining(i, -5)
    assert s.get_spool(i).remaining_g == 0


def test_start_print_is_idempotent_on_job_key():
    s = Store(":memory:")
    assert s.start_print("k", "a", "t0") == s.start_print("k", "a", "t0")


def test_only_one_open_print():
    s = Store(":memory:"); p = s.start_print("k", "a", "t0")
    assert s.open_print().id == p
    s.close_print(p, "finished", 100, "t1"); assert s.open_print() is None


def test_spool_by_serial():
    s = Store(":memory:"); i = s.add_spool("Bambu", "PLA", "#FFFFFF", serial="ABC")
    assert s.spool_by_serial("ABC").id == i and s.spool_by_serial("NOPE") is None


def test_archive_hides_from_default_list():
    s = Store(":memory:"); i = s.add_spool("A", "PLA", "#000"); s.archive(i)
    assert s.get_spool(i).status == "archived"
    assert s.list_spools() == [] and len(s.list_spools(include_archived=True)) == 1


def test_save_slot_round_trips():
    s = Store(":memory:"); i = s.add_spool("A", "PLA", "#000")
    slot = s.get_slot("ams1_tray2")
    slot.spool_id, slot.loaded, slot.material = i, True, "PLA"
    s.save_slot(slot)
    got = s.get_slot("ams1_tray2")
    assert (got.spool_id, got.loaded, got.material) == (i, True, "PLA")


def test_apply_usage_deducts_and_flags_overdraw():
    s = Store(":memory:"); i = s.add_spool("A", "PLA", "#000", remaining_g=30)
    p = s.start_print("k", "x", "t0")
    u = s.add_usage(p, "ams1_tray1", None, 42.0, False, "held")
    assert [x.id for x in s.held_usage("ams1_tray1")] == [u]
    s.apply_usage(u, i)
    sp = s.get_spool(i)
    assert (sp.remaining_g, sp.overdrawn) == (0, True)
    assert s.held_usage() == []


def test_set_progress_is_stored_on_print():
    s = Store(":memory:"); p = s.start_print("k", "x", "t0"); s.set_progress(p, 40)
    assert s.open_print().progress == 40


def test_data_survives_reopen(tmp_path):
    path = str(tmp_path / "f.db")
    s = Store(path); i = s.add_spool("A", "PLA", "#000"); s.start_print("k", "x", "t0")
    s2 = Store(path)
    assert s2.get_spool(i).brand == "A" and s2.open_print().job_key == "k"
    assert len(s2.list_slots()) == 5


def test_close_print_writes_usage_atomically_and_only_once():
    s = Store(":memory:"); i = s.add_spool("A", "PLA", "#000")
    p = s.start_print("k", "x", "t0")
    usage = [("ams1_tray1", i, 10.0, False, "applied"), ("ams1_tray2", None, 5.0, False, "held")]
    assert s.close_print(p, "finished", 100, "t1", usages=usage) is True
    assert s.close_print(p, "finished", 100, "t1", usages=usage) is False
    assert s.get_spool(i).remaining_g == 990.0 and len(s.held_usage()) == 1


def test_set_print_flags_and_get_print():
    s = Store(":memory:"); p = s.start_print("k", "x", "t0")
    s.close_print(p, "finished", 100, "t1", needs_split=True)
    s.set_print_flags(p, needs_split=False, review=True)
    pr = s.get_print(p)
    assert (pr.needs_split, pr.review) == (False, True)


def test_usage_for_print():
    s = Store(":memory:"); p = s.start_print("k", "x", "t0")
    u = s.add_usage(p, "ams1_tray1", None, 3.0, True, "held")
    assert [x.id for x in s.usage_for_print(p)] == [u] and s.usage_for_print(p)[0].estimated is True


def test_note_split_remembers_first_and_reports_changes():
    s = Store(":memory:"); p = s.start_print("k", "x", "t0")
    assert s.note_split(p, {"ams1_tray4": 263.67}) == "new"
    assert s.note_split(p, {"ams1_tray4": 263.67}) == "same"
    assert s.note_split(p, {"external": 263.67}) == "changed"
    assert s.get_print(p).split == {"ams1_tray4": 263.67}


def test_known_values_lists_used_brands_and_materials_once():
    s = Store(":memory:")
    s.add_spool("eSun", "PLA+", "#000"); s.add_spool("Bambu", "PLA", "#000")
    s.add_spool("esun", "PETG", "#000"); old = s.add_spool("Sunlu", "ASA", "#000"); s.archive(old)
    assert s.known_values("brand") == ["Bambu", "eSun", "Sunlu"]
    assert s.known_values("material") == ["ASA", "PETG", "PLA", "PLA+"]


def test_known_materials_include_what_the_printer_reports():
    s = Store(":memory:")
    sl = s.get_slot("ams1_tray2"); sl.material = "PETG-CF"; s.save_slot(sl)
    assert s.known_values("material") == ["PETG-CF"]
    assert s.known_values("brand") == []


def test_known_values_rejects_other_fields():
    import pytest
    with pytest.raises(ValueError):
        Store(":memory:").known_values("serial")


def test_canonical_reuses_existing_spelling():
    s = Store(":memory:")
    s.add_spool("eSun", "PLA+", "#000")
    assert s.canonical("brand", "  ESUN ") == "eSun"
    assert s.canonical("material", "pla+") == "PLA+"
    assert s.canonical("brand", "Polymaker") == "Polymaker"
