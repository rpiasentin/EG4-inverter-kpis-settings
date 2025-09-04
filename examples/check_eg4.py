#!/usr/bin/env python3
"""Minimal sanity-check against the EG4 API client.

Reads credentials from environment variables or a .env file:
- EG4_USERNAME
- EG4_PASSWORD
- EG4_SERIAL_NUMBER (optional; falls back to first inverter)
- EG4_BASE_URL (optional; defaults to production)
- EG4_DISABLE_VERIFY_SSL=1 (optional to disable SSL verify)
"""

import asyncio
import os
import sys

# Make `src` importable when running this script directly
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

try:
    from dotenv import load_dotenv  # type: ignore
except Exception:
    load_dotenv = lambda *args, **kwargs: None  # no-op if not installed

from eg4_inverter_api import EG4InverterAPI, EG4APIError, EG4AuthError


async def main() -> None:
    load_dotenv()

    username = os.getenv("EG4_USERNAME")
    password = os.getenv("EG4_PASSWORD")
    serial = os.getenv("EG4_SERIAL_NUMBER")
    base_url = os.getenv("EG4_BASE_URL", "https://monitor.eg4electronics.com")
    ignore_ssl = os.getenv("EG4_DISABLE_VERIFY_SSL", "0") == "1"

    if not username or not password:
        print("Missing EG4_USERNAME or EG4_PASSWORD. Set env or .env file.")
        sys.exit(1)

    api = EG4InverterAPI(username, password, base_url=base_url)
    try:
        await api.login(ignore_ssl=ignore_ssl)
        inverters = api.get_inverters()
        if not inverters:
            print("No inverters returned after login.")
            return

        print("Found inverters:")
        for idx, inv in enumerate(inverters):
            print(f"  {idx}: serial={inv.serialNum}, plant={inv.plantName}")

        if serial:
            api.set_selected_inverter(serialNum=serial)
            print(f"Selected by serial: {serial}")
        else:
            api.set_selected_inverter(inverterIndex=0)
            print("Selected inverterIndex=0")

        runtime = await api.get_inverter_runtime_async()
        print("\nRuntime:")
        print(runtime)

        energy = await api.get_inverter_energy_async()
        print("\nEnergy:")
        print(energy)

        battery = await api.get_inverter_battery_async()
        print("\nBattery summary:")
        print(battery)
        for unit in getattr(battery, "battery_units", []) or []:
            print("  ", unit)

    except EG4AuthError as e:
        print(f"Auth error: {e}")
        sys.exit(2)
    except EG4APIError as e:
        print(f"API error: {e}")
        sys.exit(3)
    finally:
        await api.close()


if __name__ == "__main__":
    asyncio.run(main())

