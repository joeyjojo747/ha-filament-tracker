"""Sensors in Home Assistant via MQTT discovery. discovery_messages is pure."""
from __future__ import annotations

import asyncio
import json
import logging

from app.db import SLOTS, Store

log = logging.getLogger("filament_tracker")

PREFIX = "homeassistant/sensor/filament_tracker"
BASE = "filament_tracker"
DEVICE = {"identifiers": ["filament_tracker"], "name": "Filament Tracker"}
UNKNOWN = "None"  # Home Assistant's MQTT sensor treats this payload as "unknown"


def _grams(value: float) -> str:
    return str(int(round(value or 0)))


def _slot_name(slot: str) -> str:
    return "External spool" if slot == "external" else f"Tray {slot[-1]}"


def _sensor(key: str, name: str) -> dict:
    return {
        "name": name,
        "unique_id": f"filament_tracker_{key}",
        "state_topic": f"{BASE}/{key}/state",
        "json_attributes_topic": f"{BASE}/{key}/attributes",
        "unit_of_measurement": "g",
        "device_class": "weight",
        "state_class": "measurement",
        "icon": "mdi:printer-3d-nozzle",
        "device": DEVICE,
    }


def discovery_messages(store: Store) -> list[tuple[str, str | None]]:
    """(topic, payload) pairs for every sensor; payload None removes the entity."""
    in_slot = {s.spool_id: s.slot for s in store.list_slots() if s.spool_id is not None}
    msgs: list[tuple[str, str | None]] = []

    for sp in store.list_spools(include_archived=True):
        key = f"spool_{sp.id}"
        if sp.status == "archived":
            msgs.append((f"{PREFIX}/{key}/config", None))
            continue
        msgs.append((f"{PREFIX}/{key}/config", json.dumps(_sensor(key, f"{sp.brand} {sp.material}"))))
        msgs.append((f"{BASE}/{key}/attributes", json.dumps({
            "brand": sp.brand, "material": sp.material, "color_hex": sp.color_hex,
            "slot": in_slot.get(sp.id)})))
        msgs.append((f"{BASE}/{key}/state", _grams(sp.remaining_g)))

    for slot in store.list_slots():
        key = f"slot_{slot.slot}"
        sp = store.get_spool(slot.spool_id) if slot.spool_id is not None else None
        msgs.append((f"{PREFIX}/{key}/config", json.dumps(_sensor(key, _slot_name(slot.slot)))))
        msgs.append((f"{BASE}/{key}/attributes", json.dumps({
            "spool_id": sp.id if sp else None,
            "brand": sp.brand if sp else None,
            "material": sp.material if sp else None,
            "color_hex": sp.color_hex if sp else None})))
        msgs.append((f"{BASE}/{key}/state", _grams(sp.remaining_g) if sp else UNKNOWN))
    return msgs


class Publisher:
    """Publishes discovery messages, retained, through any client with async publish()."""

    def __init__(self, client):
        self.client = client

    async def sync(self, store: Store) -> None:
        if self.client is None:
            return
        for topic, payload in discovery_messages(store):
            await self.client.publish(topic, "" if payload is None else payload, retain=True)


def mqtt_settings_from_service(body: dict) -> dict | None:
    """Turn Supervisor's GET /services/mqtt reply into aiomqtt.Client keyword arguments."""
    if not isinstance(body, dict) or body.get("result") != "ok" or not body.get("data"):
        return None
    d = body["data"]
    return {"hostname": d["host"], "port": int(d.get("port") or 1883),
            "username": d.get("username"), "password": d.get("password")}


async def fetch_mqtt_settings(token: str, url: str = "http://supervisor/services/mqtt") -> dict | None:
    import aiohttp
    try:
        async with aiohttp.ClientSession(headers={"Authorization": f"Bearer {token}"}) as session:
            async with session.get(url) as resp:
                return mqtt_settings_from_service(await resp.json(content_type=None))
    except Exception:
        return None


class MqttLink:
    """Keeps one connection to the broker; republishes everything on every (re)connect.

    Publishes while disconnected are dropped: the full sync on reconnect covers them.
    """

    def __init__(self, settings: dict, store: Store):
        self.settings, self.store = settings, store
        self._client = None

    async def publish(self, topic: str, payload: str, retain: bool = False) -> None:
        client = self._client
        if client is None:
            return
        try:
            await client.publish(topic, payload, qos=1, retain=retain)
        except Exception as e:  # connection dropped mid-sync; run() reconnects
            log.warning("MQTT publish failed: %s", e)

    async def run(self) -> None:
        import aiomqtt
        delay = 1
        while True:
            try:
                async with aiomqtt.Client(identifier="filament_tracker", **self.settings) as client:
                    self._client = client
                    log.info("connected to MQTT broker")
                    delay = 1
                    await Publisher(self).sync(self.store)
                    async for _ in client.messages:  # nothing subscribed; raises when the link drops
                        pass
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("MQTT connection lost (%s); retrying in %ss", e, delay)
            finally:
                self._client = None
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)
