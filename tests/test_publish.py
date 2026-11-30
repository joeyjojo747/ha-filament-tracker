import json

import pytest

from app.db import Store
from app.publish import Publisher, discovery_messages, mqtt_settings_from_service
from app.tracker import assign, on_tray
from tests.helpers import tray


@pytest.fixture
def s():
    return Store(":memory:")


def test_active_spool_gets_config_and_state(s):
    i = s.add_spool("eSun", "PLA+", "#000000", remaining_g=612)
    msgs = dict(discovery_messages(s))
    cfg = json.loads(msgs[f"homeassistant/sensor/filament_tracker/spool_{i}/config"])
    assert cfg["unit_of_measurement"] == "g" and cfg["unique_id"] == f"filament_tracker_spool_{i}"
    assert (cfg["name"], cfg["device_class"], cfg["state_class"]) == ("eSun PLA+", "weight", "measurement")
    assert cfg["state_topic"] == f"filament_tracker/spool_{i}/state"
    assert cfg["device"] == {"identifiers": ["filament_tracker"], "name": "Filament Tracker"}
    assert msgs[f"filament_tracker/spool_{i}/state"] == "612"


def test_spool_attributes_carry_slot(s):
    i = s.add_spool("eSun", "PLA+", "#000000"); on_tray(s, "ams1_tray3", tray(), False); assign(s, "ams1_tray3", i)
    msgs = dict(discovery_messages(s))
    cfg = json.loads(msgs[f"homeassistant/sensor/filament_tracker/spool_{i}/config"])
    attrs = json.loads(msgs[cfg["json_attributes_topic"]])
    assert attrs == {"brand": "eSun", "material": "PLA+", "color_hex": "#000000", "slot": "ams1_tray3"}


def test_archived_spool_is_removed(s):
    i = s.add_spool("A", "PLA", "#000"); s.archive(i)
    assert dict(discovery_messages(s))[f"homeassistant/sensor/filament_tracker/spool_{i}/config"] is None


def test_slot_sensor_reflects_assignment(s):
    i = s.add_spool("A", "PLA", "#000", remaining_g=240); assign(s, "ams1_tray2", i)
    assert dict(discovery_messages(s))["filament_tracker/slot_ams1_tray2/state"] == "240"


def test_every_slot_has_a_sensor_and_empty_ones_are_unknown(s):
    msgs = dict(discovery_messages(s))
    for slot in ("ams1_tray1", "ams1_tray2", "ams1_tray3", "ams1_tray4", "external"):
        cfg = json.loads(msgs[f"homeassistant/sensor/filament_tracker/slot_{slot}/config"])
        assert cfg["unique_id"] == f"filament_tracker_slot_{slot}"
        assert msgs[f"filament_tracker/slot_{slot}/state"] == "None"   # MQTT's "unknown" payload


class FakeClient:
    def __init__(self):
        self.published = []

    async def publish(self, topic, payload=None, retain=False):
        self.published.append((topic, payload, retain))


async def test_publisher_sends_everything_retained_and_empty_payload_to_remove(s):
    i = s.add_spool("A", "PLA", "#000"); s.archive(i)
    client = FakeClient()
    await Publisher(client).sync(s)
    assert all(retain for _, _, retain in client.published)
    assert (f"homeassistant/sensor/filament_tracker/spool_{i}/config", "", True) in client.published


async def test_publisher_without_client_does_nothing(s):
    await Publisher(None).sync(s)   # MQTT not available: sensors disabled, no error


def test_mqtt_settings_from_supervisor_service():
    body = {"result": "ok", "data": {"host": "core-mosquitto", "port": 1883, "ssl": False,
                                     "username": "addons", "password": "pw", "protocol": "3.1.1"}}
    assert mqtt_settings_from_service(body) == {"hostname": "core-mosquitto", "port": 1883,
                                                "username": "addons", "password": "pw"}
    assert mqtt_settings_from_service({"result": "error", "message": "nope"}) is None
