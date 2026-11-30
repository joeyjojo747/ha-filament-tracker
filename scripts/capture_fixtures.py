"""Capture Home Assistant entity states as test fixtures. Read-only.

Only ever issues GET requests to /api/states. It never calls a service and
never prints the token.

    python scripts/capture_fixtures.py list [filter]       # default filter: p1s_r2d2
    python scripts/capture_fixtures.py save NAME=ENTITY_ID [NAME=ENTITY_ID ...]

`save` writes tests/fixtures/NAME.json in HA state-object shape
({"entity_id", "state", "attributes"}).
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
PLACEHOLDER = "PASTE_YOUR_LONG_LIVED_TOKEN_HERE"


def read_env() -> tuple[str, str]:
    env: dict[str, str] = {}
    path = ROOT / ".env"
    if not path.exists():
        sys.exit(".env not found in the project folder")
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    url, token = env.get("HA_URL", "").rstrip("/"), env.get("HA_TOKEN", "")
    if not url or not token or token == PLACEHOLDER:
        sys.exit("Set HA_URL and HA_TOKEN in .env first")
    return url, token


def get(url: str, token: str, path: str):
    req = urllib.request.Request(
        f"{url}/api/states{path}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        sys.exit(f"GET /api/states{path} failed: HTTP {e.code}")
    except urllib.error.URLError as e:
        sys.exit(f"Could not reach Home Assistant at {url}: {e.reason}")


def cmd_list(url: str, token: str, needle: str) -> None:
    states = get(url, token, "")
    for s in sorted(states, key=lambda s: s["entity_id"]):
        if needle.lower() in s["entity_id"].lower():
            name = s.get("attributes", {}).get("friendly_name", "")
            print(f"{s['entity_id']:<60} {str(s['state'])[:20]:<20} {name}")


def cmd_save(url: str, token: str, pairs: list[str]) -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for pair in pairs:
        if "=" not in pair:
            sys.exit(f"Expected NAME=ENTITY_ID, got {pair!r}")
        name, entity_id = pair.split("=", 1)
        s = get(url, token, f"/{entity_id}")
        out = {"entity_id": s["entity_id"], "state": s["state"], "attributes": s.get("attributes", {})}
        dest = FIXTURES / f"{name}.json"
        dest.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"saved {dest.relative_to(ROOT)}  ({entity_id}, state={s['state']!r})")


def main(argv: list[str]) -> None:
    if not argv or argv[0] not in ("list", "save"):
        sys.exit(__doc__)
    url, token = read_env()
    if argv[0] == "list":
        cmd_list(url, token, argv[1] if len(argv) > 1 else "p1s_r2d2")
    else:
        cmd_save(url, token, argv[1:])


if __name__ == "__main__":
    main(sys.argv[1:])
