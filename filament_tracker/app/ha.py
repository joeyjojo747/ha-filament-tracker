"""Home Assistant shell: websocket subscription, REST state reads, phone notifications.

Read-only towards the printer: the only service ever called is notify.<service>.
Besides the printer's entities it listens to tag_scanned, the event the Home Assistant
phone app fires when it reads an NFC tag.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Awaitable, Callable

import aiohttp

from app.bambu import parse_tray, parse_tray_weights, print_phase
from app.db import SLOTS, Store
from app.tracker import Action, on_print_status, on_print_weight, on_tag, on_tray, reconcile

log = logging.getLogger("filament_tracker")

UNAVAILABLE = {"state": "unavailable", "attributes": {}}


AMS_MODELS = ("ams", "ams_2_pro")  # outlines the Trays page can draw


@dataclass
class Config:
    tray_entities: dict[str, str]
    print_status_entity: str
    print_progress_entity: str
    print_weight_entity: str
    task_name_entity: str
    notify_service: str
    panel_url: str
    ams_model: str = "ams"

    @classmethod
    def load(cls, path: str = "/data/options.json") -> "Config":
        with open(path, encoding="utf-8") as f:
            o = json.load(f)
        service = str(o["notify_service"]).strip()
        if service.startswith("notify."):
            service = service[len("notify."):]
        return cls(
            tray_entities={slot: o[f"{slot}_entity"] for slot in SLOTS},
            print_status_entity=o["print_status_entity"],
            print_progress_entity=o["print_progress_entity"],
            print_weight_entity=o["print_weight_entity"],
            task_name_entity=o["task_name_entity"],
            notify_service=service,
            panel_url=str(o.get("panel_url") or "").strip(),  # "" = ask the Supervisor
            ams_model=o.get("ams_model") if o.get("ams_model") in AMS_MODELS else "ams",
        )

    def all_entities(self) -> list[str]:
        return [*self.tray_entities.values(), self.print_status_entity, self.print_progress_entity,
                self.print_weight_entity, self.task_name_entity]


def _slot_label(slot: str) -> str:
    return "External spool" if slot == "external" else f"Tray {slot[-1]}"


def notification_for(action: Action, store: Store) -> tuple[str, str, str] | None:
    """(title, message, tag) for an action that asks the owner something, else None."""
    if action.kind == "ask_spool":
        return (f"{_slot_label(action.slot)} loaded", "Which spool went in?",
                f"filament_ask_spool_{action.slot}")
    if action.kind == "ask_runout":
        return (f"{_slot_label(action.slot)} emptied during print", "Did the spool run out?",
                f"filament_ask_runout_{action.slot}")
    if action.kind == "ask_split":
        pr = store.get_print(action.print_id)
        name = pr.task_name if pr else "A print"
        return ("Print needs splitting", f"{name}: enter grams per tray.",
                f"filament_ask_split_{action.print_id}")
    if action.kind == "tag_unknown":
        return ("Tag not linked", "Open a spool and tap Link NFC tag, then tap this tag again.", "filament_tag")
    if not action.kind.startswith("tag_"):
        return None
    sp = store.get_spool(action.spool_id)
    name = f"{sp.brand} {sp.material}" if sp else "A spool"
    if action.kind == "tag_linked":
        return ("NFC tag linked", name, "filament_tag")
    if action.kind == "tag_taken":
        return ("Tag already linked", f"This tag is on {name}. Unlink it there first.", "filament_tag")
    if action.kind == "tag_assigned":  # same tag as the question, so it replaces it on the phone
        return (f"{_slot_label(action.slot)}: {name}", "Spool set by NFC tag.", f"filament_ask_spool_{action.slot}")
    if action.kind == "tag_choose_tray":
        return ("Which tray?", f"{name}: more than one tray is waiting. Pick the one it went into.", "filament_tag")
    if action.kind == "tag_open":
        return (name, f"{round(sp.remaining_g) if sp else 0} g left.", "filament_tag")
    return None


def notification_path(action: Action) -> str:
    """Page a notification opens, relative to the app's panel ("" = the Trays page)."""
    if action.kind == "tag_unknown":
        return "spools"
    if action.kind in ("tag_linked", "tag_taken", "tag_choose_tray", "tag_open"):
        return f"spool/{action.spool_id}"
    return ""


def panel_url_from_self_info(body: dict) -> str | None:
    """The sidebar page of this app, from Supervisor's GET /addons/self/info reply.

    The slug depends on where the app was installed from (local_..., or a hash of the
    repository), so it is read at start-up rather than fixed in the options.
    """
    if not isinstance(body, dict) or body.get("result") != "ok":
        return None
    slug = (body.get("data") or {}).get("slug")
    return f"/hassio/ingress/{slug}" if slug else None


async def fetch_panel_url(token: str, url: str = "http://supervisor/addons/self/info") -> str | None:
    try:
        async with aiohttp.ClientSession(headers={"Authorization": f"Bearer {token}"}) as session:
            async with session.get(url) as resp:
                if resp.status >= 400:
                    return None
                return panel_url_from_self_info(await resp.json(content_type=None))
    except Exception:
        return None


def _number(state: dict) -> float | None:
    try:
        return float(state.get("state"))
    except (TypeError, ValueError):
        return None


class HA:
    def __init__(self, token: str, ws_url: str = "ws://supervisor/core/websocket",
                 rest_url: str = "http://supervisor/core/api"):
        self._token = token
        self._ws_url = ws_url
        self._rest = rest_url.rstrip("/")
        self._session: aiohttp.ClientSession | None = None

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(headers={"Authorization": f"Bearer {self._token}"})
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()

    async def _get_state(self, entity_id: str) -> dict:
        async with self._http().get(f"{self._rest}/states/{entity_id}") as resp:
            if resp.status == 404:
                return dict(UNAVAILABLE)
            resp.raise_for_status()
            return await resp.json()

    async def get_states(self, entity_ids) -> dict[str, dict]:
        ids = list(dict.fromkeys(entity_ids))
        results = await asyncio.gather(*(self._get_state(e) for e in ids))
        return dict(zip(ids, results))

    async def notify(self, service: str, title: str, message: str, tag: str, url: str) -> None:
        body = {"title": title, "message": message, "data": {"tag": tag, "url": url, "clickAction": url}}
        try:
            async with self._http().post(f"{self._rest}/services/notify/{service}", json=body) as resp:
                if resp.status >= 400:
                    log.warning("notify.%s failed: HTTP %s", service, resp.status)
        except aiohttp.ClientError as e:
            log.warning("notify.%s failed: %s", service, e)

    async def subscribe(self, entity_ids, callback: Callable[[str, dict], Awaitable],
                        on_reconnect: Callable[[], Awaitable] | None = None,
                        on_tag: Callable[[str], Awaitable] | None = None) -> None:
        """Run forever: deliver state changes of entity_ids to callback, reconnecting with backoff.

        on_reconnect is awaited after every successful subscription, so changes missed
        while disconnected are picked up. on_tag, when given, gets the tag id of every
        tag_scanned event (an NFC tag read by the phone app).
        """
        delay = 1
        while True:
            try:
                async with self._http().ws_connect(self._ws_url, heartbeat=30) as ws:
                    msg = await ws.receive_json()
                    if msg.get("type") == "auth_required":
                        await ws.send_json({"type": "auth", "access_token": self._token})
                        msg = await ws.receive_json()
                    if msg.get("type") != "auth_ok":
                        raise ConnectionError(f"websocket auth failed: {msg.get('type')}")
                    await ws.send_json({"id": 1, "type": "subscribe_trigger",
                                        "trigger": {"platform": "state", "entity_id": list(entity_ids)}})
                    if on_tag is not None:
                        await ws.send_json({"id": 2, "type": "subscribe_events", "event_type": "tag_scanned"})
                    log.info("connected to Home Assistant")
                    delay = 1
                    if on_reconnect is not None:
                        await on_reconnect()
                    async for raw in ws:
                        if raw.type != aiohttp.WSMsgType.TEXT:
                            break
                        data = json.loads(raw.data)
                        if data.get("type") == "result" and not data.get("success", True):
                            raise ConnectionError(f"subscribe failed: {data.get('error')}")
                        if data.get("type") != "event":
                            continue
                        if data.get("id") == 2:
                            tag_id = (data.get("event", {}).get("data") or {}).get("tag_id")
                            if tag_id and on_tag is not None:
                                try:
                                    await on_tag(str(tag_id))
                                except Exception:
                                    log.exception("error handling tag scan")
                            continue
                        trig = data.get("event", {}).get("variables", {}).get("trigger", {})
                        to_state = trig.get("to_state")
                        if not to_state:
                            continue
                        try:
                            await callback(trig.get("entity_id") or to_state.get("entity_id"), to_state)
                        except Exception:  # one bad event must not drop the subscription
                            log.exception("error handling state change")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("Home Assistant connection lost (%s); retrying in %ss", e, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Runner:
    def __init__(self, store: Store, ha, cfg: Config):
        self.store, self.ha, self.cfg = store, ha, cfg
        self.on_actions: Callable[[list[Action]], Awaitable] | None = None
        self._slot_of = {e: slot for slot, e in cfg.tray_entities.items()}
        self._lock = asyncio.Lock()

    # -- entry points ----------------------------------------------------------
    async def start(self) -> None:
        try:
            await self.resync()
        except Exception as e:  # Core not up yet: subscribe retries, and resyncs once connected
            log.warning("first read of Home Assistant failed (%s); will retry", e)
        await self.ha.subscribe(self.cfg.all_entities(), self.handle_state, on_reconnect=self.resync,
                                on_tag=self.handle_tag)

    async def resync(self) -> None:
        """Read every entity and bring the store in line (start-up and after reconnect)."""
        async with self._lock:
            states = await self.ha.get_states(self.cfg.all_entities())
            # first the print: close one that ended while we were away, or open one already running
            actions = self._status_actions(states)
            printing = self.store.open_print() is not None
            trays = {slot: parse_tray(states[e]) for slot, e in self.cfg.tray_entities.items()}
            actions += reconcile(self.store, trays, printing)
            log.info("reconciled %d slots", len(trays))
        await self._dispatch(actions)

    async def handle_state(self, entity_id: str, state: dict) -> None:
        async with self._lock:
            actions: list[Action] = []
            if entity_id in self._slot_of:
                printing = self.store.open_print() is not None
                actions = on_tray(self.store, self._slot_of[entity_id], parse_tray(state), printing)
            elif entity_id == self.cfg.print_progress_entity:
                p, value = self.store.open_print(), _number(state)
                if p is not None and value is not None:
                    self.store.set_progress(p.id, value)
            elif entity_id == self.cfg.print_weight_entity:
                actions = on_print_weight(self.store, parse_tray_weights(state)[1])
            elif entity_id == self.cfg.print_status_entity:
                if print_phase(state.get("state")) in ("active", "finished", "failed", "idle"):
                    others = await self.ha.get_states([
                        self.cfg.print_weight_entity, self.cfg.print_progress_entity,
                        self.cfg.task_name_entity, self.cfg.tray_entities["external"]])
                    actions = self._status_actions({**others, self.cfg.print_status_entity: state})
        await self._dispatch(actions)

    async def handle_tag(self, tag_id: str) -> None:
        async with self._lock:
            actions = on_tag(self.store, tag_id, time.monotonic())
        await self._dispatch(actions)

    # -- internals -------------------------------------------------------------
    def _status_actions(self, states: dict[str, dict]) -> list[Action]:
        phase = print_phase(states[self.cfg.print_status_entity].get("state"))
        if phase == "other":
            return []
        open_ = self.store.open_print()
        progress = _number(states.get(self.cfg.print_progress_entity, UNAVAILABLE)) or 0.0
        if open_ is not None:
            progress = max(progress, open_.progress)
        total, by_slot = parse_tray_weights(states.get(self.cfg.print_weight_entity, UNAVAILABLE))
        task = states.get(self.cfg.task_name_entity, UNAVAILABLE).get("state")
        task = task if task not in (None, "", "unknown", "unavailable") else ""  # "" = not known now
        external = parse_tray(states.get(self.cfg.tray_entities["external"], UNAVAILABLE))
        return on_print_status(self.store, phase, task, progress, total, by_slot,
                               external.available and external.active, _now())

    async def _dispatch(self, actions: list[Action]) -> None:
        for a in actions:
            note = notification_for(a, self.store)
            if note is not None:
                title, message, tag = note
                path = notification_path(a)
                url = f"{self.cfg.panel_url.rstrip('/')}/{path}" if path else self.cfg.panel_url
                await self.ha.notify(self.cfg.notify_service, title, message, tag, url)
        if actions and self.on_actions is not None:
            await self.on_actions(actions)
