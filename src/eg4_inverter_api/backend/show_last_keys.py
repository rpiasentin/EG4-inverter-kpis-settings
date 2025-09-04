#!/usr/bin/env python3
"""Print key names for the latest sample payloads (compact).

Outputs 4 lines:
- runtime_keys: pipe-separated keys
- energy_keys: pipe-separated keys
- battery_keys: pipe-separated keys (top-level, excluding battery_units)
- battery_unit_keys: pipe-separated keys (union across units)
"""

import json
from eg4_inverter_api.backend.db import latest_samples


def _keys_of(json_text: str):
    try:
        obj = json.loads(json_text or "{}")
        if isinstance(obj, dict):
            return sorted(obj.keys())
        return []
    except Exception:
        return []


def main() -> None:
    rows = latest_samples(1)
    if not rows:
        print("runtime_keys:")
        print("energy_keys:")
        print("battery_keys:")
        print("battery_unit_keys:")
        return

    r = rows[0]
    runtime = r.get("runtime", "")
    energy = r.get("energy", "")
    battery = r.get("battery", "")

    r_keys = _keys_of(runtime)
    e_keys = _keys_of(energy)
    try:
        b_obj = json.loads(battery or "{}")
    except Exception:
        b_obj = {}
    b_keys = []
    unit_keys = []
    if isinstance(b_obj, dict):
        b_keys = sorted([k for k in b_obj.keys() if k != "battery_units"])
        units = b_obj.get("battery_units", [])
        if isinstance(units, list):
            key_union = set()
            for u in units:
                if isinstance(u, dict):
                    key_union.update(u.keys())
            unit_keys = sorted(key_union)

    print("runtime_keys:" + ("|".join(r_keys)))
    print("energy_keys:" + ("|".join(e_keys)))
    print("battery_keys:" + ("|".join(b_keys)))
    print("battery_unit_keys:" + ("|".join(unit_keys)))


if __name__ == "__main__":
    main()

