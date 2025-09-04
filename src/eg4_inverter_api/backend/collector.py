#!/usr/bin/env python3
"""Periodic collector that logs inverter data into SQLite.

Usage examples:
  python -m eg4_inverter_api.backend.collector --iterations 5 --interval 60

Reads credentials from .env or environment:
  EG4_USERNAME, EG4_PASSWORD, EG4_SERIAL_NUMBER (optional), EG4_BASE_URL (optional)

DB location configurable via:
  EG4_DB_PATH or EG4_DB_DIR + EG4_DB_FILENAME
"""

import argparse
import asyncio
import json
import os
import sys
import time
import datetime as dt

try:
    from dotenv import load_dotenv  # type: ignore
except Exception:  # pragma: no cover
    def load_dotenv(*args, **kwargs):
        return None

from eg4_inverter_api import EG4InverterAPI
from eg4_inverter_api.exceptions import EG4APIError, EG4AuthError
from eg4_inverter_api.backend.db import create_all, insert_sample, count_samples


async def collect_once(api: EG4InverterAPI) -> None:
    runtime = await api.get_inverter_runtime_async()
    energy = await api.get_inverter_energy_async()
    battery = await api.get_inverter_battery_async()

    def to_dict(obj):
        return getattr(obj, "to_dict", lambda: {})() if obj else {}

    selected = api.get_selected_inverter()
    serial = getattr(selected, "serialNum", None) if selected else None
    insert_sample(
        runtime=to_dict(runtime),
        energy=to_dict(energy),
        battery=to_dict(battery),
        serial=serial,
        ts=dt.datetime.utcnow(),
    )


async def main() -> int:
    parser = argparse.ArgumentParser(description="EG4 periodic collector")
    parser.add_argument("--iterations", type=int, default=5, help="Number of samples to collect (0 for infinite)")
    parser.add_argument("--interval", type=int, default=60, help="Interval seconds between samples")
    parser.add_argument("--timeout", type=int, default=45, help="HTTP timeout seconds per request")
    args = parser.parse_args()

    # Load .env from explicit path if provided
    env_path = os.getenv("EG4_ENV_PATH")
    if env_path and os.path.exists(env_path):
        load_dotenv(env_path)
    else:
        load_dotenv()
    username = os.getenv("EG4_USERNAME")
    password = os.getenv("EG4_PASSWORD")
    serial = os.getenv("EG4_SERIAL_NUMBER")
    base_url = os.getenv("EG4_BASE_URL")
    ignore_ssl = os.getenv("EG4_DISABLE_VERIFY_SSL", "0") == "1"

    if not username or not password:
        print("Missing EG4_USERNAME or EG4_PASSWORD. Set env or .env file.")
        return 2

    create_all()

    api = EG4InverterAPI(username, password, base_url=base_url, timeout_seconds=args.timeout)
    try:
        await api.login(ignore_ssl=ignore_ssl)
        inverters = api.get_inverters()
        if not inverters:
            print("No inverters returned after login.")
            return 3
        if serial:
            api.set_selected_inverter(serialNum=serial)
        else:
            api.set_selected_inverter(inverterIndex=0)

        print(f"Starting collection: iterations={args.iterations}, interval={args.interval}s")
        start_count = count_samples()
        i = 0
        def _iterable(n: int):
            if n and n > 0:
                for k in range(n):
                    yield k
            else:
                k = 0
                while True:
                    yield k
                    k += 1
        for i in _iterable(args.iterations):
            t0 = time.time()
            try:
                await collect_once(api)
                new_count = count_samples()
                if args.iterations and args.iterations > 0:
                    print(f"[{i+1}/{args.iterations}] collected (total rows: {new_count})")
                else:
                    print(f"[{i+1}] collected (total rows: {new_count})")
            except (EG4AuthError, EG4APIError) as e:
                print(f"API error while collecting: {e}")
            elapsed = time.time() - t0
            sleep_for = max(0, args.interval - int(elapsed))
            if (not args.iterations or i < args.iterations - 1) and sleep_for > 0:
                await asyncio.sleep(sleep_for)

        end_count = count_samples()
        print(f"Done. Rows before: {start_count}, rows after: {end_count}")
        return 0
    finally:
        await api.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
