#!/usr/bin/env python3
"""Periodic settings sync writer for SQLite.

Usage examples:
  python -m eg4_inverter_api.backend.settings_sync --interval 300 --timeout 120

Reads credentials from .env or environment:
  EG4_USERNAME, EG4_PASSWORD, EG4_SERIAL_NUMBER (optional), EG4_BASE_URL (optional)
  EG4_ENV_PATH (optional path to .env)

DB location configurable via:
  EG4_DB_PATH or EG4_DB_DIR + EG4_DB_FILENAME
"""

import argparse
import asyncio
import os
import datetime as dt

try:
    from dotenv import load_dotenv  # type: ignore
except Exception:  # pragma: no cover
    def load_dotenv(*args, **kwargs):
        return None

from eg4_inverter_api import EG4InverterAPI
from eg4_inverter_api.exceptions import EG4APIError, EG4AuthError
from eg4_inverter_api.backend.db import create_all, insert_settings


async def run_once(api: EG4InverterAPI, serial: str | None) -> bool:
    params = await api.read_settings_async()
    pdict = getattr(params, "to_dict", lambda: {})()
    pdict = {k: v for k, v in pdict.items() if k not in {"success"}}
    insert_settings(pdict, serial=serial, ts=dt.datetime.utcnow())
    return True


async def main() -> int:
    parser = argparse.ArgumentParser(description="EG4 periodic settings sync")
    parser.add_argument("--interval", type=int, default=300, help="Interval seconds between full reads")
    parser.add_argument("--timeout", type=int, default=120, help="HTTP timeout seconds per read")
    args = parser.parse_args()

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

        print(f"Starting settings sync: interval={args.interval}s")
        while True:
            try:
                await run_once(api, serial=getattr(api.get_selected_inverter(), "serialNum", None))
                print(f"[{dt.datetime.utcnow().isoformat()}Z] settings synced")
            except (EG4AuthError, EG4APIError) as e:
                print(f"API error while syncing settings: {e}")
            await asyncio.sleep(args.interval)
    finally:
        await api.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

