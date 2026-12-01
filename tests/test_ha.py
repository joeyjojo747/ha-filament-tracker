import asyncio
import json
from dataclasses import dataclass

import pytest
from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestServer

from app.db import Store
from app.ha import HA, Config, Runner, notification_for, notification_path
from app.tracker import Action, assign
from tests.conftest import load

P = "sensor.p1s_01p00a450601013"
TRAYS = {
    "ams1_tray1": f"{P}_ams_1_tray_1", "ams1_tray2": f"{P}_ams_1_tray_2",
    "ams1_tray3": f"{P}_ams_1_tray_3", "ams1_tray4": f"{P}_ams_1_tray_4",
    "external": f"{P}_externalspool_external_spool",
}


def make_cfg():
    return Config(tray_entities=dict(TRAYS), print_status_entity=f"{P}_print_status",
                  print_progress_entity=f"{P}_print_progress", print_weight_entity=f"{P}_print_weight",
                  task_name_entity=f"{P}_task_name", notify_service="mobile_app_phone",
                  panel_url="/hassio/ingress/local_filament_tracker")


@dataclass
class Note:
    service: str
    title: str
    message: str
    tag: str
    url: str


class FakeHA:
    def __init__(self):
        self.states: dict[str, dict] = {}
        self.calls: list[str] = []
        self.notified: list[Note] = []

    async def get_states(self, entity_ids):
        self.calls.append("get_states")
        return {e: self.states.get(e, {"state": "unavailable", "attributes": {}}) for e in entity_ids}

    async def subscribe(self, entity_ids, callback, on_reconnect=None, on_tag=None):
        self.calls.append("subscribe")
        self.subscribed = list(entity_ids)
        self.on_tag = on_tag

    async def notify(self, service, title, message, tag, url):
        self.notified.append(Note(service, title, message, tag, url))


def idle_states(cfg, tray2_untagged=False):
    st = {
        cfg.tray_entities["ams1_tray1"]: load("tray_bambu.json"),
        cfg.tray_entities["ams1_tray2"]: load("tray_third_party.json") if tray2_untagged else load("tray_empty.json"),
        cfg.tray_entities["ams1_tray3"]: load("tray_empty.json"),
        cfg.tray_entities["ams1_tray4"]: load("tray_bambu_2.json"),
        cfg.tray_entities["external"]: load("external_spool.json"),
        cfg.print_status_entity: {"state": "idle", "attributes": {}},
        cfg.print_progress_entity: {"state": "0", "attributes": {}},
        cfg.task_name_entity: load("task_name.json"),
    }
    return st


@pytest.fixture
def s():
    return Store(":memory:")


@pytest.fixture
def cfg():
    return make_cfg()


@pytest.fixture
def fake(cfg):
    f = FakeHA()
    f.states = idle_states(cfg)
    return f


def usages(s):
    return [u for p in s.list_prints() for u in s.usage_for_print(p.id)]


async def started(s, fake, cfg, spool_in_tray1=False):
    r = Runner(s, fake, cfg)
    await r.start()
    if spool_in_tray1:
        # tray 1 holds a Bambu spool (assigned by tag at start); keep it the only loaded tray
        assert s.get_slot("ams1_tray1").spool_id is not None
        await r.handle_state(cfg.tray_entities["ams1_tray4"], load("tray_empty.json"))
    fake.notified.clear()
    return r


async def test_start_reconciles_trays_before_subscribing(s, fake, cfg):
    fake.states = idle_states(cfg, tray2_untagged=True)
    await Runner(s, fake, cfg).start()
    assert fake.notified[0].title == "Tray 2 loaded" and fake.calls[:2] == ["get_states", "subscribe"]
    assert set(fake.subscribed) >= set(TRAYS.values()) | {cfg.print_status_entity, cfg.print_progress_entity}


async def test_print_weight_is_read_at_end_of_print(s, fake, cfg):
    r = await started(s, fake, cfg)
    await r.handle_state(cfg.print_status_entity, {"state": "running", "attributes": {}})
    fake.states[cfg.print_weight_entity] = load("print_weight_single.json")
    await r.handle_state(cfg.print_status_entity, {"state": "finish", "attributes": {}})
    assert s.list_prints()[0].outcome == "finished"
    assert s.list_prints()[0].task_name == "skimmer_lid_v7"


async def test_notification_tag_is_per_slot(s, fake, cfg):
    r = await started(s, fake, cfg)
    await r.handle_state(cfg.tray_entities["ams1_tray2"], load("tray_third_party.json"))
    await r.handle_state(cfg.tray_entities["ams1_tray3"], load("tray_third_party.json"))
    assert {n.tag for n in fake.notified} == {"filament_ask_spool_ams1_tray2", "filament_ask_spool_ams1_tray3"}
    assert all(n.url == cfg.panel_url and n.service == "mobile_app_phone" for n in fake.notified)


async def test_progress_is_remembered_for_failed_print(s, fake, cfg):
    r = await started(s, fake, cfg, spool_in_tray1=True)
    await r.handle_state(cfg.print_status_entity, {"state": "running", "attributes": {}})
    await r.handle_state(cfg.print_progress_entity, {"state": "40", "attributes": {}})
    fake.states[cfg.print_progress_entity] = {"state": "0", "attributes": {}}  # sensor resets on failure
    fake.states[cfg.print_weight_entity] = {"state": "50", "attributes": {}}
    await r.handle_state(cfg.print_status_entity, {"state": "failed", "attributes": {}})
    assert usages(s)[0].grams == 20.0


async def test_unavailable_tray_does_nothing(s, fake, cfg):
    r = await started(s, fake, cfg)
    before = s.get_slot("ams1_tray1").spool_id
    await r.handle_state(cfg.tray_entities["ams1_tray1"], {"state": "unavailable", "attributes": {}})
    assert s.get_slot("ams1_tray1").spool_id == before and fake.notified == []


async def test_print_that_ended_while_app_was_down_is_closed_on_start(s, fake, cfg):
    r = await started(s, fake, cfg, spool_in_tray1=True)
    await r.handle_state(cfg.print_status_entity, {"state": "running", "attributes": {}})
    fake.states[cfg.print_status_entity] = {"state": "finish", "attributes": {}}
    fake.states[cfg.print_weight_entity] = {"state": "10", "attributes": {}}
    fake.states[cfg.tray_entities["ams1_tray4"]] = load("tray_empty.json")
    await Runner(s, fake, cfg).start()                       # restart
    await Runner(s, fake, cfg).start()                       # and again
    assert len(s.list_prints()) == 1 and s.list_prints()[0].outcome == "finished"
    assert len(usages(s)) == 1


async def test_on_actions_hook_receives_actions(s, fake, cfg):
    got = []
    r = Runner(s, fake, cfg)

    async def hook(actions):
        got.extend(actions)
    r.on_actions = hook
    fake.states = idle_states(cfg, tray2_untagged=True)
    await r.start()
    assert any(a.kind == "ask_spool" for a in got)


def test_notification_copy(s):
    p = s.start_print("bracket_v3|t0", "bracket_v3", "t0")
    assert notification_for(Action("ask_spool", slot="ams1_tray2"), s) == (
        "Tray 2 loaded", "Which spool went in?", "filament_ask_spool_ams1_tray2")
    assert notification_for(Action("ask_spool", slot="external"), s)[0] == "External spool loaded"
    assert notification_for(Action("ask_runout", slot="ams1_tray3"), s) == (
        "Tray 3 emptied during print", "Did the spool run out?", "filament_ask_runout_ams1_tray3")
    assert notification_for(Action("ask_split", print_id=p), s) == (
        "Print needs splitting", "bracket_v3: enter grams per tray.", f"filament_ask_split_{p}")
    assert notification_for(Action("publish"), s) is None


def test_config_from_options(tmp_path):
    opts = {"ams1_tray1_entity": "a", "ams1_tray2_entity": "b", "ams1_tray3_entity": "c",
            "ams1_tray4_entity": "d", "external_entity": "e", "print_status_entity": "ps",
            "print_progress_entity": "pp", "print_weight_entity": "pw", "task_name_entity": "tn",
            "notify_service": "notify.mobile_app_phone", "panel_url": "/x"}
    path = tmp_path / "options.json"; path.write_text(json.dumps(opts))
    c = Config.load(str(path))
    assert c.tray_entities == {"ams1_tray1": "a", "ams1_tray2": "b", "ams1_tray3": "c",
                               "ams1_tray4": "d", "external": "e"}
    assert c.notify_service == "mobile_app_phone" and c.panel_url == "/x"


# -- the real HA client against a local stand-in server -----------------------

@pytest.fixture
async def server():
    seen = {"posts": [], "auth": None}

    async def state(request):
        assert request.headers["Authorization"] == "Bearer T"
        eid = request.match_info["eid"]
        if eid == "sensor.missing":
            return web.json_response({"message": "Entity not found."}, status=404)
        return web.json_response({"entity_id": eid, "state": "7", "attributes": {"a": 1}})

    async def notify(request):
        seen["posts"].append((request.match_info["svc"], await request.json()))
        return web.json_response([])

    async def ws(request):
        sock = web.WebSocketResponse()
        await sock.prepare(request)
        await sock.send_json({"type": "auth_required"})
        msg = await sock.receive_json()
        seen["auth"] = msg
        await sock.send_json({"type": "auth_ok"})
        sub = await sock.receive_json()
        seen["sub"] = sub
        await sock.send_json({"id": sub["id"], "type": "result", "success": True})
        await sock.send_json({"id": sub["id"], "type": "event", "event": {"variables": {"trigger": {
            "entity_id": "sensor.x", "to_state": {"entity_id": "sensor.x", "state": "on", "attributes": {}}}}}})
        tags = await sock.receive_json()
        seen["tags"] = tags
        await sock.send_json({"id": tags["id"], "type": "result", "success": True})
        await sock.send_json({"id": tags["id"], "type": "event", "event": {
            "event_type": "tag_scanned", "data": {"tag_id": "abc-123", "device_id": "phone"}}})
        async for m in sock:
            if m.type == WSMsgType.CLOSE:
                break
        return sock

    app = web.Application()
    app.router.add_get("/api/states/{eid}", state)
    app.router.add_post("/api/services/notify/{svc}", notify)
    app.router.add_get("/api/websocket", ws)
    srv = TestServer(app)
    await srv.start_server()
    yield srv, seen
    await srv.close()


async def test_real_client_get_states_and_notify(server):
    srv, seen = server
    ha = HA("T", ws_url=str(srv.make_url("/api/websocket")), rest_url=str(srv.make_url("/api")))
    try:
        got = await ha.get_states(["sensor.a", "sensor.missing"])
        assert got["sensor.a"] == {"entity_id": "sensor.a", "state": "7", "attributes": {"a": 1}}
        assert got["sensor.missing"]["state"] == "unavailable"
        await ha.notify("mobile_app_phone", "T1", "M1", "tag1", "/x")
        assert seen["posts"] == [("mobile_app_phone", {
            "title": "T1", "message": "M1", "data": {"tag": "tag1", "url": "/x", "clickAction": "/x"}})]
    finally:
        await ha.close()


async def test_real_client_subscribe_delivers_state_changes(server):
    srv, seen = server
    ha = HA("T", ws_url=str(srv.make_url("/api/websocket")), rest_url=str(srv.make_url("/api")))
    got = asyncio.Queue()

    async def cb(entity_id, state):
        await got.put((entity_id, state["state"]))

    task = asyncio.create_task(ha.subscribe(["sensor.x"], cb))
    try:
        assert await asyncio.wait_for(got.get(), 5) == ("sensor.x", "on")
        assert seen["auth"] == {"type": "auth", "access_token": "T"}
        assert seen["sub"]["type"] == "subscribe_trigger"
        assert seen["sub"]["trigger"]["entity_id"] == ["sensor.x"]
    finally:
        task.cancel()
        await ha.close()


async def test_split_seen_mid_print_is_used_at_finish(s, fake, cfg):
    fake.states[cfg.tray_entities["ams1_tray4"]] = load("tray_third_party_2.json")
    r = await started(s, fake, cfg)
    from app.tracker import assign as _assign
    i = s.add_spool("Siddament", "PETG", "#FFFFFF"); _assign(s, "ams1_tray4", i)
    await r.handle_state(cfg.print_status_entity, {"state": "prepare", "attributes": {}})
    await r.handle_state(cfg.print_weight_entity, load("print_weight_split_tray4.json"))
    fake.states[cfg.print_weight_entity] = load("print_weight_single.json")   # split gone again
    await r.handle_state(cfg.print_status_entity, {"state": "finish", "attributes": {}})
    assert s.get_spool(i).remaining_g == 1000.0 - 263.67


async def test_failed_first_resync_does_not_stop_the_app(s, fake, cfg):
    calls = {"n": 0}
    real = fake.get_states

    async def flaky(ids):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("core not up yet")
        return await real(ids)
    fake.get_states = flaky
    await Runner(s, fake, cfg).start()
    assert "subscribe" in fake.calls


# -- the page a notification opens -------------------------------------------------

def test_panel_url_left_empty_in_options_stays_empty(tmp_path):
    opts = {f"{k}_entity": "x" for k in TRAYS} | {
        "print_status_entity": "ps", "print_progress_entity": "pp", "print_weight_entity": "pw",
        "task_name_entity": "tn", "notify_service": "mobile_app_phone"}
    path = tmp_path / "options.json"; path.write_text(json.dumps(opts))
    assert Config.load(str(path)).panel_url == ""


def test_panel_url_from_self_info_uses_the_installed_slug():
    from app.ha import panel_url_from_self_info
    body = {"result": "ok", "data": {"slug": "a1b2c3d4_filament_tracker", "ingress_url": "/api/x/"}}
    assert panel_url_from_self_info(body) == "/hassio/ingress/a1b2c3d4_filament_tracker"
    assert panel_url_from_self_info({"result": "error", "message": "no"}) is None
    assert panel_url_from_self_info({}) is None


async def test_fetch_panel_url_reads_supervisor_self_info():
    from app.ha import fetch_panel_url

    async def info(request):
        assert request.headers["Authorization"] == "Bearer T"
        return web.json_response({"result": "ok", "data": {"slug": "abc_filament_tracker"}})

    app = web.Application()
    app.router.add_get("/addons/self/info", info)
    srv = TestServer(app)
    await srv.start_server()
    try:
        assert await fetch_panel_url("T", str(srv.make_url("/addons/self/info"))) == \
            "/hassio/ingress/abc_filament_tracker"
        assert await fetch_panel_url("T", str(srv.make_url("/nope"))) is None
    finally:
        await srv.close()


# -- NFC tags ----------------------------------------------------------------
async def test_real_client_subscribe_delivers_tag_scans(server):
    srv, seen = server
    ha = HA("T", ws_url=str(srv.make_url("/api/websocket")), rest_url=str(srv.make_url("/api")))
    got = asyncio.Queue()

    async def cb(entity_id, state):
        pass

    async def tag(tag_id):
        await got.put(tag_id)

    task = asyncio.create_task(ha.subscribe(["sensor.x"], cb, on_tag=tag))
    try:
        assert await asyncio.wait_for(got.get(), 5) == "abc-123"
        assert seen["tags"]["type"] == "subscribe_events" and seen["tags"]["event_type"] == "tag_scanned"
        assert seen["tags"]["id"] != seen["sub"]["id"]
    finally:
        task.cancel()
        await ha.close()


async def test_runner_subscribes_to_tag_scans(s, fake, cfg):
    r = await started(s, fake, cfg)
    assert fake.on_tag == r.handle_tag


async def test_tag_scan_assigns_waiting_tray_and_notifies(s, fake, cfg):
    fake.states = idle_states(cfg, tray2_untagged=True)
    r = await started(s, fake, cfg)
    i = s.add_spool("Sid", "PETG", "#222222"); s.set_tag(i, "abc")
    seen = []

    async def hook(actions):
        seen.extend(actions)
    r.on_actions = hook
    await r.handle_tag("abc")
    assert s.get_slot("ams1_tray2").spool_id == i
    assert [n.title for n in fake.notified] == ["Tray 2: Sid PETG"]
    assert fake.notified[0].tag == "filament_ask_spool_ams1_tray2"  # replaces the question
    assert any(a.kind == "publish" for a in seen)


async def test_tag_scan_with_nothing_waiting_opens_the_spool(s, fake, cfg):
    r = await started(s, fake, cfg)
    i = s.add_spool("Sid", "PETG", "#222222"); s.set_tag(i, "abc")
    await r.handle_tag("abc")
    assert fake.notified[0].url == f"/hassio/ingress/local_filament_tracker/spool/{i}"


def test_tag_notification_copy(s):
    i = s.add_spool("Sid", "PETG", "#222222", remaining_g=640.4)
    j = s.add_spool("eSun", "PLA+", "#ffffff")
    assert notification_for(Action("tag_linked", spool_id=i), s) == (
        "NFC tag linked", "Sid PETG", "filament_tag")
    assert notification_for(Action("tag_taken", spool_id=j), s) == (
        "Tag already linked", "This tag is on eSun PLA+. Unlink it there first.", "filament_tag")
    assert notification_for(Action("tag_unknown"), s) == (
        "Tag not linked", "Open a spool and tap Link NFC tag, then tap this tag again.", "filament_tag")
    assert notification_for(Action("tag_assigned", slot="ams1_tray3", spool_id=i), s) == (
        "Tray 3: Sid PETG", "Spool set by NFC tag.", "filament_ask_spool_ams1_tray3")
    assert notification_for(Action("tag_choose_tray", spool_id=i), s) == (
        "Which tray?", "Sid PETG: more than one tray is waiting. Pick the one it went into.", "filament_tag")
    assert notification_for(Action("tag_open", spool_id=i), s) == ("Sid PETG", "640 g left.", "filament_tag")


def test_notification_paths():
    assert notification_path(Action("tag_open", spool_id=4)) == "spool/4"
    assert notification_path(Action("tag_choose_tray", spool_id=4)) == "spool/4"
    assert notification_path(Action("tag_taken", spool_id=4)) == "spool/4"
    assert notification_path(Action("tag_linked", spool_id=4)) == "spool/4"
    assert notification_path(Action("tag_unknown")) == "spools"
    assert notification_path(Action("ask_spool", slot="ams1_tray2")) == ""
    assert notification_path(Action("tag_assigned", slot="ams1_tray2", spool_id=4)) == ""
