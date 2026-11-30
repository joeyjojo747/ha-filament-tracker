"""Entry point: python -m app.main (inside Home Assistant only; needs SUPERVISOR_TOKEN)."""
from __future__ import annotations

import asyncio
import logging
import os

from app.db import Store
from app.ha import HA, Config, Runner

log = logging.getLogger("filament_tracker")


async def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ["SUPERVISOR_TOKEN"]
    cfg = Config.load("/data/options.json")
    store = Store("/data/filament.db")
    ha = HA(token)
    runner = Runner(store, ha, cfg)
    try:
        await runner.start()
    finally:
        await ha.close()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
