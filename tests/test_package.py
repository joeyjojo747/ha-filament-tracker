import json
import re
from pathlib import Path

from app.ha import Config

ROOT = Path(__file__).parent.parent / "filament_tracker"


def _block(text, name):
    m = re.search(rf"^{name}:\n((?:  .*\n)+)", text, re.M)
    return dict(line.strip().split(": ", 1) for line in m.group(1).splitlines())


def test_config_yaml_options_load_into_config(tmp_path):
    text = (ROOT / "config.yaml").read_text()
    options, schema = _block(text, "options"), _block(text, "schema")
    assert set(options) | {"notify_service", "panel_url"} == set(schema)
    assert schema["panel_url"] == "str?"                # optional: read from the Supervisor
    assert "notify_service" not in options            # required, no default
    path = tmp_path / "options.json"
    path.write_text(json.dumps({**options, "notify_service": "mobile_app_x"}))
    cfg = Config.load(str(path))
    assert cfg.tray_entities["external"].endswith("_externalspool_external_spool")
    assert cfg.print_weight_entity.endswith("_print_weight")


def test_ingress_port_matches_app():
    from app import main
    assert "ingress_port: 8099" in (ROOT / "config.yaml").read_text() and main.PORT == 8099


def test_config_ams_model_default_and_fallback(tmp_path):
    options = _block((ROOT / "config.yaml").read_text(), "options")
    path = tmp_path / "options.json"
    for given, expected in ((options.get("ams_model"), "ams"), ("bogus", "ams"), ("ams_2_pro", "ams_2_pro")):
        path.write_text(json.dumps({**options, "ams_model": given, "notify_service": "x"}))
        assert Config.load(str(path)).ams_model == expected
