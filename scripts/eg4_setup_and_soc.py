#!/usr/bin/env python3
"""Interactive CLI: save EG4 creds to .env and print SOC.

Steps:
- Prompt for username/password (masked), optionally reuse existing .env values
- Login to EG4 API, list available inverters
- Let user choose inverter (default: first)
- Save `.env` with EG4_USERNAME, EG4_PASSWORD, EG4_SERIAL_NUMBER
- Query battery info and print overall and per-unit SOC
"""

import asyncio
import os
import sys
from getpass import getpass
from typing import Dict, List, Optional


# Ensure `src` is importable when running directly
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from eg4_inverter_api import EG4InverterAPI, EG4APIError, EG4AuthError  # type: ignore


ENV_PATH = os.path.join(ROOT, ".env")


def load_env(path: str) -> Dict[str, str]:
    env: Dict[str, str] = {}
    if not os.path.exists(path):
        return env
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip()
    except Exception:
        pass
    return env


def save_env(path: str, updates: Dict[str, str]) -> None:
    env = load_env(path)
    env.update(updates)
    lines = [f"{k}={env[k]}" for k in sorted(env.keys())]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def prompt(default: Optional[str], label: str, secret: bool = False) -> str:
    if secret:
        entered = getpass(f"{label}{' [' + default + ']' if default else ''}: ")
    else:
        entered = input(f"{label}{' [' + default + ']' if default else ''}: ")
    if entered.strip():
        return entered.strip()
    return default or ""


async def run() -> int:
    print("Configure EG4 credentials and display State of Charge (SOC)\n")

    existing = load_env(ENV_PATH)
    username = prompt(existing.get("EG4_USERNAME"), "EG4 Username")
    password_default = "********" if existing.get("EG4_PASSWORD") else None
    password_input = prompt(password_default, "EG4 Password", secret=True)
    password = (
        existing.get("EG4_PASSWORD") if password_input == "********" else password_input
    )

    base_url = prompt(
        existing.get("EG4_BASE_URL", "https://monitor.eg4electronics.com"),
        "EG4 Base URL",
    )

    if not username or not password:
        print("Username and password are required.")
        return 1

    api = EG4InverterAPI(username, password, base_url=base_url)
    try:
        await api.login()
    except EG4AuthError as e:
        print(f"Login failed: {e}")
        return 2
    except Exception as e:
        print(f"Unexpected error during login: {e}")
        return 3

    inverters = api.get_inverters() or []
    if not inverters:
        print("No inverters found for this account.")
        return 4

    print("\nAvailable inverters:")
    for idx, inv in enumerate(inverters):
        print(f"  {idx}: serial={inv.serialNum} plant={inv.plantName}")

    default_index = 0
    serial_from_env = existing.get("EG4_SERIAL_NUMBER")
    if serial_from_env:
        for i, inv in enumerate(inverters):
            if inv.serialNum == serial_from_env:
                default_index = i
                break

    selected_raw = prompt(str(default_index), "Select inverter index")
    try:
        sel_idx = int(selected_raw)
    except ValueError:
        sel_idx = default_index

    if sel_idx < 0 or sel_idx >= len(inverters):
        print("Invalid selection; defaulting to index 0.")
        sel_idx = 0

    api.set_selected_inverter(inverterIndex=sel_idx)
    selected = inverters[sel_idx]

    # Save .env
    save_env(
        ENV_PATH,
        {
            "EG4_USERNAME": username,
            "EG4_PASSWORD": password,
            "EG4_SERIAL_NUMBER": selected.serialNum or "",
            "EG4_BASE_URL": base_url,
        },
    )
    print(f"\nSaved credentials and inverter to {ENV_PATH}")

    # Fetch battery info and compute SOC
    try:
        battery = await api.get_inverter_battery_async()
    except EG4APIError as e:
        print(f"API error while fetching battery info: {e}")
        return 5
    finally:
        await api.close()

    # Compute overall SOC if possible
    overall_soc = None
    try:
        rc = getattr(battery, "remainCapacity", None)
        fc = getattr(battery, "fullCapacity", None)
        if rc is not None and fc:
            overall_soc = (float(rc) / float(fc)) * 100.0
    except Exception:
        overall_soc = None

    print("\nState of Charge (SOC):")
    if overall_soc is not None:
        print(f"  Overall SOC: {overall_soc:.1f}%")
    else:
        print("  Overall SOC: unavailable")

    # Print all top-level battery fields
    print("\nBattery data (top-level):")
    bdict = getattr(battery, "to_dict", lambda: {})()
    for key in sorted(k for k in bdict.keys() if k != "battery_units"):
        print(f"  {key}: {bdict[key]}")

    # Print full per-unit data, including element names (field names)
    units = bdict.get("battery_units", []) or []
    if units:
        print("\nBattery units:")
        for u in units:
            print(f"  - Unit:")
            for k in sorted(u.keys()):
                print(f"      {k}: {u[k]}")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
