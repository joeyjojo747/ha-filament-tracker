import pytest

from app.bambu import TrayState, parse_tray, parse_tray_weights, print_phase
from tests.conftest import load


def test_bambu_tray_has_serial():
    t = parse_tray(load("tray_bambu.json"))
    assert t.available and not t.empty and t.serial not in (None, "")


def test_bambu_serial_is_tray_uuid_not_chip_uid():
    # tag_uid differs per RFID chip side; tray_uuid is the spool serial
    assert parse_tray(load("tray_bambu.json")).serial == "77A555589B2944F082AD1BABAB817CCE"


def test_untagged_tray_has_no_serial():
    # serial of all zeros or empty string means no tag
    assert parse_tray(load("tray_third_party.json")).serial is None


def test_tray_material_name_and_colour_from_live_attributes():
    t = parse_tray(load("tray_third_party.json"))
    assert (t.material, t.name, t.color_hex) == ("PETG", "Siddament PETG Overhang Tuned", "#F72323")


def test_empty_tray():
    assert parse_tray(load("tray_empty.json")).empty is True


@pytest.mark.parametrize("s", ["unavailable", "unknown"])
def test_unavailable_tray(s):
    assert parse_tray({"state": s, "attributes": {}}).available is False


def test_external_spool_active_flag():
    st = load("external_spool.json")
    assert parse_tray(st).active is False
    st["attributes"]["active"] = True
    assert parse_tray(st).active is True


def test_multicolour_weights_sum_to_total():
    # real 4-colour print (4-At-Once-Filament-Swatch, 2026-11-30), captured at "running"
    total, by_slot = parse_tray_weights(load("print_weight_multi.json"))
    assert total == 6.9
    assert by_slot == {"ams1_tray1": 1.42, "ams1_tray2": 2.07, "ams1_tray3": 1.82, "ams1_tray4": 1.59}
    assert abs(sum(by_slot.values()) - total) < 0.05


def test_live_single_tray_print_weight_has_no_split():
    assert parse_tray_weights(load("print_weight_single.json")) == (263.67, None)


def test_no_split_returns_none():
    assert parse_tray_weights({"state": "12.5", "attributes": {}}) == (12.5, None)


def test_non_numeric_total():
    assert parse_tray_weights({"state": "unknown", "attributes": {}}) == (None, None)


@pytest.mark.parametrize("status,phase", [
    ("prepare", "active"), ("running", "active"), ("pause", "active"),
    ("finish", "finished"), ("failed", "failed"), ("idle", "idle"), ("offline", "other")])
def test_print_phase(status, phase):
    assert print_phase(status) == phase


def test_live_print_status_is_finished():
    assert print_phase(load("print_status.json")["state"]) == "finished"


def test_live_split_attribute_maps_to_slot():
    assert parse_tray_weights(load("print_weight_split_tray4.json")) == (263.67, {"ams1_tray4": 263.67})


def test_live_external_spool_key_maps_to_external():
    assert parse_tray_weights(load("print_weight_split_external.json")) == (263.67, {"external": 263.67})


def test_live_empty_tray_has_no_serial_or_material():
    t = parse_tray(load("tray_empty.json"))
    assert (t.empty, t.serial, t.material) == (True, None, "")


# -- AMS estimate of what is left (owner decision 2026-11-30) --------------------

def test_bambu_tray_reports_remaining_percent_and_labelled_weight():
    t = parse_tray(load("tray_bambu.json"))          # remain 95, tray_weight "1000"
    assert (t.remain_pct, t.label_g) == (95.0, 1000.0)


def test_untagged_tray_has_no_remaining_estimate():
    t = parse_tray(load("tray_third_party.json"))    # remain -1, tray_weight "0"
    assert (t.remain_pct, t.label_g) == (None, None)


def test_remaining_percent_ignored_when_the_ams_does_not_track_it():
    st = load("tray_bambu.json")
    st["attributes"] = {**st["attributes"], "remain_enabled": False}
    assert parse_tray(st).remain_pct is None
