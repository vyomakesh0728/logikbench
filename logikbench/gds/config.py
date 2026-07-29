import json
import os


_PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(
    _PACKAGE_ROOT, "targets", "asap7", "gds.json"
)


def load_gds_config(group, name, override=None, clock_ns=None):
    with open(CONFIG_PATH) as f:
        data = json.load(f)
    settings = dict(data["default"])
    settings.update(data["chips"].get(f"{group}/{name}", {}))
    if override:
        with open(override) as f:
            settings.update(json.load(f))
    if clock_ns is not None:
        settings["clock_ns"] = clock_ns
    return settings
