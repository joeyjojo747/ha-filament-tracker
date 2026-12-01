"""Entry point: python -m app.main (inside Home Assistant only; needs SUPERVISOR_TOKEN).

Runs the Home Assistant Runner, keeps the MQTT sensors in step, and serves the pages
with uvicorn on port 8099 (ingress).
"""
from __future__ import annotations

import asyncio
import logging
import os

import uvicorn

from app.db import Store
from app.ha import HA, Config, Runner, fetch_panel_url
from app.publish import MqttLink, Publisher, fetch_mqtt_settings
from app.web import create_app

log = logging.getLogger("filament_tracker")
PORT = 8099


async def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ["SUPERVISOR_TOKEN"]
    cfg = Config.load("/data/options.json")
    if not cfg.panel_url:
        cfg.panel_url = await fetch_panel_url(token) or "/"
    log.info("notifications open %s", cfg.panel_url)
    store = Store("/data/filament.db")
    ha = HA(token)
    runner = Runner(store, ha, cfg)

    tasks = []
    settings = await fetch_mqtt_settings(token)
    if settings is None:
        log.warning("MQTT not available, sensors disabled")
        publisher = Publisher(None)
    else:
        link = MqttLink(settings, store)
        publisher = Publisher(link)
        tasks.append(link.run())

    async def republish(_actions=None) -> None:
        await publisher.sync(store)

    runner.on_actions = republish
    server = uvicorn.Server(uvicorn.Config(create_app(store, republish, ams_model=cfg.ams_model), host="0.0.0.0", port=PORT,
                                           log_level="warning"))
    try:
        await asyncio.gather(runner.start(), server.serve(), *tasks)
    finally:
        await ha.close()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
