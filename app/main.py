"""Entry point: python -m app.main (inside Home Assistant only; needs SUPERVISOR_TOKEN).

Runs the Home Assistant Runner and serves the pages with uvicorn on port 8099 (ingress).
"""
from __future__ import annotations

import asyncio
import logging
import os

import uvicorn

from app.db import Store
from app.ha import HA, Config, Runner
from app.web import create_app

log = logging.getLogger("filament_tracker")
PORT = 8099


async def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ["SUPERVISOR_TOKEN"]
    cfg = Config.load("/data/options.json")
    store = Store("/data/filament.db")
    ha = HA(token)
    runner = Runner(store, ha, cfg)

    async def on_change() -> None:
        pass  # Task 7 republishes sensors here

    server = uvicorn.Server(uvicorn.Config(create_app(store, on_change), host="0.0.0.0", port=PORT,
                                           log_level="warning"))
    try:
        await asyncio.gather(runner.start(), server.serve())
    finally:
        await ha.close()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
