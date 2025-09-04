#!/usr/bin/env python3
"""Console CLI for configuring EG4 credentials and interactive settings ops.

Features:
- Configure and persist EG4 credentials in a `.env` file
- Select an inverter
- Interactively view and manage Settings (full, quick, debug)

When installed in editable mode, `.env` is written at the repository root; in
regular installs it is written to the current working directory.
"""

import asyncio
import datetime as _dt
import os
import sys
try:
    from zoneinfo import ZoneInfo  # Python 3.9+
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore
from getpass import getpass
from typing import Dict, Optional

from . import EG4InverterAPI
from .exceptions import EG4APIError, EG4AuthError
from .backend.db import (
    create_all as _db_create_all,
    insert_settings as _db_insert_settings,
    latest_settings_ts as _db_latest_settings_ts,
    latest_settings as _db_latest_settings,
)
from .settings_categories import categorize_settings, get_essentials

# Simple ANSI colors for emphasis in the CLI
_GREEN = "\033[92m"
_GRAY = "\033[90m"
_RESET = "\033[0m"
_DENVER_TZ = ZoneInfo("America/Denver") if ZoneInfo else None

def _denver_now_str() -> str:
    if _DENVER_TZ:
        return _dt.datetime.now(_DENVER_TZ).strftime("%Y-%m-%d %H:%M:%S")
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def _fmt_denver_from_utc(ts_utc: Optional[_dt.datetime]) -> str:
    if not ts_utc:
        return "never"
    try:
        if ts_utc.tzinfo is None:
            ts_utc = ts_utc.replace(tzinfo=_dt.timezone.utc)
        if _DENVER_TZ:
            return ts_utc.astimezone(_DENVER_TZ).strftime("%Y-%m-%d %H:%M:%S")
        return ts_utc.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ts_utc.strftime("%Y-%m-%d %H:%M:%S")


def _detect_env_path() -> str:
    # Allow override via env var
    override = os.getenv("EG4_ENV_PATH")
    if override:
        return override
    base = os.getcwd()
    pkg_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    if os.path.isdir(os.path.join(pkg_root, ".git")) or os.path.exists(os.path.join(pkg_root, "pyproject.toml")):
        base = pkg_root
    # Prefer .env.local for secrets; fallback to .env
    env_local = os.path.join(base, ".env.local")
    if os.path.exists(env_local):
        return env_local
    return os.path.join(base, ".env.local")


def _load_env(path: str) -> Dict[str, str]:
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


def _save_env(path: str, updates: Dict[str, str]) -> None:
    env = _load_env(path)
    env.update(updates)
    lines = [f"{k}={env[k]}" for k in sorted(env.keys())]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _prompt(default: Optional[str], label: str, secret: bool = False) -> str:
    prompt_text = f"{label}{' [' + default + ']' if default else ''}: "
    entered = getpass(prompt_text) if secret else input(prompt_text)
    if entered.strip():
        return entered.strip()
    return default or ""


def _prompt_yes_no(label: str, default: bool = False) -> bool:
    suffix = " [Y/n]" if default else " [y/N]"
    ans = input(f"{label}{suffix}: ").strip().lower()
    if ans == 'b' or ans == '\x1b':
        # Treat back/escape as a cancel (no)
        return False
    if not ans:
        return default
    return ans in ("y", "yes")


def _read_keypress_sync(prompt: str = "") -> str:
    """Read a single keypress without requiring Enter. Fallback to input()."""
    try:
        import termios
        import tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            if prompt:
                sys.stdout.write(prompt)
                sys.stdout.flush()
            tty.setraw(fd)
            ch = sys.stdin.read(1)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
            if prompt:
                sys.stdout.write("\n")
                sys.stdout.flush()
        return ch
    except Exception:
        try:
            return (input(prompt) or "").strip()[:1]
        except EOFError:
            return ""


def _is_back_key(ch: str) -> bool:
    return ch in ('b', 'B', '\x1b')


def _print_paginated(lines, page_size: int = 20) -> None:
    """Print a list of strings with pagination (space to continue)."""
    try:
        total = len(lines)
    except Exception:
        lines = list(lines)
        total = len(lines)
    idx = 0
    while idx < total:
        end = min(idx + page_size, total)
        for line in lines[idx:end]:
            print(line)
        idx = end
        if idx < total:
            remaining = total - idx
            key = _read_keypress_sync(f"-- {remaining} more -- press space to continue, any key to stop -- ")
            if key != ' ':
                break


async def run() -> int:
    print("Configure EG4 credentials and open settings menu\n")

    env_path = _detect_env_path()
    existing = _load_env(env_path)

    print("Keys: Enter=submit • Ctrl+C=exit")
    username = _prompt(existing.get("EG4_USERNAME"), "EG4 Username")
    password_default = "********" if existing.get("EG4_PASSWORD") else None
    print("Keys: Enter=submit • Ctrl+C=exit")
    password_input = _prompt(password_default, "EG4 Password", secret=True)
    password = (
        existing.get("EG4_PASSWORD") if password_input == "********" else password_input
    )

    print("Keys: Enter=submit • Ctrl+C=exit")
    base_url = _prompt(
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

    print("Keys: digits select • Enter=default • b/ESC=quit")
    selected_raw = _prompt(str(default_index), "Select inverter index")
    try:
        sel_idx = int(selected_raw)
    except ValueError:
        sel_idx = default_index

    if sel_idx < 0 or sel_idx >= len(inverters):
        print("Invalid selection; defaulting to index 0.")
        sel_idx = 0

    api.set_selected_inverter(inverterIndex=sel_idx)
    selected = inverters[sel_idx]

    _save_env(
        env_path,
        {
            "EG4_USERNAME": username,
            "EG4_PASSWORD": password,
            "EG4_SERIAL_NUMBER": selected.serialNum or "",
            "EG4_BASE_URL": base_url,
        },
    )
    print(f"\nSaved credentials and inverter to {env_path}")

    # Ensure DB exists and detect initial last settings sync time
    try:
        _db_create_all()
    except Exception:
        pass

    selected_serial = getattr(selected, "serialNum", None)
    last_settings_full_read_ts: Optional[_dt.datetime] = None
    # Track if a successful full settings update happened in this CLI session
    session_settings_updated: bool = False
    try:
        last_settings_full_read_ts = _db_latest_settings_ts(serial=selected_serial)
    except Exception:
        last_settings_full_read_ts = None

    # Background sync state and diagnostics
    bg_sync_status: str = "pending"
    settings_sync_lock = asyncio.Lock()
    # Track transient UI state for settings submenu actions
    settings_busy: bool = False
    last_settings_change_ok: bool = False
    bg_sync_in_progress: bool = False
    bg_sync_started_utc: Optional[_dt.datetime] = None
    bg_next_eta_utc: Optional[_dt.datetime] = None
    bg_attempt: int = 0
    bg_last_error: Optional[str] = None

    def _fmt_td(seconds: float) -> str:
        try:
            seconds = int(max(0, seconds))
            m, s = divmod(seconds, 60)
            h, m = divmod(m, 60)
            if h:
                return f"{h}h {m}m {s}s"
            if m:
                return f"{m}m {s}s"
            return f"{s}s"
        except Exception:
            return "-"

    def _sync_status_line() -> str:
        now = _dt.datetime.utcnow()
        parts = []
        if bg_sync_in_progress and bg_sync_started_utc:
            elapsed = (now - bg_sync_started_utc).total_seconds()
            parts.append(f"reading ({_fmt_td(elapsed)})")
        else:
            parts.append(bg_sync_status or "idle")
        if last_settings_full_read_ts:
            try:
                age = (now - last_settings_full_read_ts).total_seconds()
                parts.append(f"last ok {_fmt_td(age)} ago")
            except Exception:
                pass
        if bg_next_eta_utc:
            try:
                eta = (bg_next_eta_utc - now).total_seconds()
                if eta > 0:
                    parts.append(f"next in {_fmt_td(eta)}")
            except Exception:
                pass
        if bg_last_error and ("ok" not in (bg_sync_status or "").lower()):
            err = bg_last_error.replace("\n", " ")
            if len(err) > 80:
                err = err[:77] + "..."
            parts.append(f"last err: {err}")
        return " | ".join(parts)

    def _print_diagnostics() -> None:
        now = _dt.datetime.utcnow()
        print("\nDiagnostics:")
        try:
            print(f"  Base URL: {base_url}")
        except Exception:
            pass
        try:
            print(f"  Selected serial: {selected_serial}")
        except Exception:
            pass
        print(f"  Sync: {_sync_status_line()}")
        print(f"  Attempt: {bg_attempt}")
        print(f"  In progress: {bg_sync_in_progress}")
        if bg_sync_started_utc:
            try:
                elapsed = (now - bg_sync_started_utc).total_seconds()
                print(f"  Started: {bg_sync_started_utc.isoformat()}Z  Elapsed: {int(elapsed)}s")
            except Exception:
                print(f"  Started: {bg_sync_started_utc}")
        if last_settings_full_read_ts:
            try:
                age = int((now - last_settings_full_read_ts).total_seconds())
                print(f"  Last OK: {last_settings_full_read_ts.isoformat()}Z  Age: {age}s")
            except Exception:
                print(f"  Last OK: {last_settings_full_read_ts}")
        if bg_next_eta_utc:
            try:
                eta = int((bg_next_eta_utc - now).total_seconds())
                if eta > 0:
                    print(f"  Next ETA: {bg_next_eta_utc.isoformat()}Z  In: {eta}s")
            except Exception:
                print(f"  Next ETA: {bg_next_eta_utc}")
        if bg_last_error:
            print(f"  Last error: {bg_last_error}")
        print(f"  Session updated: {session_settings_updated}")
        print(f"  Settings busy: {settings_busy}")

    async def _bg_settings_sync() -> None:
        nonlocal last_settings_full_read_ts
        nonlocal bg_sync_status
        nonlocal session_settings_updated
        nonlocal bg_sync_in_progress, bg_sync_started_utc, bg_next_eta_utc, bg_attempt, bg_last_error
        try:
            interval = 300
            loop = asyncio.get_running_loop()
            while True:
                t0 = loop.time()
                try:
                    async with settings_sync_lock:
                        bg_attempt += 1
                        bg_sync_in_progress = True
                        bg_sync_started_utc = _dt.datetime.utcnow()
                        bg_last_error = None
                        bg_sync_status = f"reading settings (attempt {bg_attempt})"
                        params = await asyncio.wait_for(api.read_settings_async(), timeout=120)
                        pdict = getattr(params, "to_dict", lambda: {})()
                        pdict = {k: v for k, v in pdict.items() if k not in {"success"}}
                        try:
                            row_id = _db_insert_settings(pdict, serial=selected_serial, ts=_dt.datetime.utcnow())
                            last_settings_full_read_ts = _dt.datetime.utcnow()
                            session_settings_updated = True
                            bg_sync_status = f"ok (row {row_id})"
                        except Exception:
                            bg_sync_status = "db insert failed"
                except asyncio.TimeoutError:
                    bg_sync_status = "timeout; retrying"
                    bg_last_error = "read_settings timed out"
                except EG4AuthError:
                    bg_sync_status = "auth error; re-login"
                    bg_last_error = "authentication failed"
                except EG4APIError as e:
                    bg_sync_status = "api error; retrying"
                    try:
                        bg_last_error = str(e)
                    except Exception:
                        bg_last_error = "API error"
                except Exception as e:
                    bg_sync_status = "error; retrying"
                    bg_last_error = str(e)
                finally:
                    bg_sync_in_progress = False
                # Maintain at-most-once per interval cadence
                elapsed = loop.time() - t0
                sleep_for = interval - elapsed
                if sleep_for < 0:
                    sleep_for = 0
                try:
                    bg_next_eta_utc = _dt.datetime.utcnow() + _dt.timedelta(seconds=int(sleep_for))
                except Exception:
                    bg_next_eta_utc = None
                await asyncio.sleep(sleep_for)
        except asyncio.CancelledError:
            # Task cancelled during quit; update status and exit quietly
            bg_sync_status = "stopped"
            return

    bg_task: Optional[asyncio.Task] = asyncio.create_task(_bg_settings_sync())

    try:
        # Helper to determine if Settings should be green (fresh + seen this session)
        def _is_settings_green() -> bool:
            if not (session_settings_updated and last_settings_full_read_ts):
                return False
            try:
                # Settings are considered fresh within last 120 seconds
                return ((_dt.datetime.utcnow() - last_settings_full_read_ts).total_seconds() <= 120)
            except Exception:
                return False

        def _render_menu() -> None:
            now_txt = _denver_now_str()
            last_txt = _fmt_denver_from_utc(last_settings_full_read_ts)
            # Settings option turns green only if we had a successful
            # full settings update in THIS session and it's fresh (<=10 min)
            fresh = _is_settings_green()
            print(f"\n[{now_txt}]  Last settings full read: {last_txt}  |  Sync: {_sync_status_line()}")
            print("\nWhat would you like to dump?")
            print("  1) Runtime")
            print("  2) Energy")
            print("  3) Battery")
            s4 = f"{_GREEN}  4) Settings{_RESET}" if fresh else "  4) Settings"
            print(s4)
            print("  5) All")
            print("  0) Quit")
            print("  Keys: digits select • d=diagnostics • b/ESC=quit")
            print("  d) Diagnostics")

        async def _read_choice_with_refresh() -> str:
            # Render once; wait for a single keypress (no Enter required)
            _render_menu()
            loop = asyncio.get_running_loop()
            def _blocking_input() -> str:
                try:
                    ch = _read_keypress_sync("Select an option: ")
                    return '0' if _is_back_key(ch) else ch
                except EOFError:
                    return "0"
            return await loop.run_in_executor(None, _blocking_input)

        async def _settings_submenu() -> None:
            nonlocal last_settings_full_read_ts
            nonlocal session_settings_updated
            nonlocal settings_busy
            nonlocal last_settings_change_ok
            def _render_settings_menu() -> None:
                now_txt = _denver_now_str()
                last_txt = _fmt_denver_from_utc(last_settings_full_read_ts)
                print(f"\n[{now_txt}]  Last settings full read: {last_txt}  |  Sync: {_sync_status_line()}")
                banner = "Settings menu:"
                fresh120 = _is_settings_green()
                # Render all items green when fresh; gray when busy or stale
                color_prefix = _GRAY if (settings_busy or not fresh120) else _GREEN
                color_suffix = _RESET if (settings_busy or not fresh120 or color_prefix) else ""
                print(f"\n{color_prefix}{banner}{color_suffix}")
                print(f"{color_prefix}  1) Full settings (view/edit){color_suffix}")
                print(f"{color_prefix}  2) Settings (quick){color_suffix}")
                print(f"{color_prefix}  3) Settings (debug raw){color_suffix}")
                print(f"{color_prefix}  4) Essentials (view){color_suffix}")
                print(f"{color_prefix}  5) Categories (view/edit){color_suffix}")
                print("  0) Back")
                print("  Keys: digits select • d=diagnostics • b/ESC=back")
                print("  d) Diagnostics")

            async def _read_settings_choice() -> str:
                # Render once; wait for a single keypress (no Enter required)
                _render_settings_menu()
                loop = asyncio.get_running_loop()
                def _blocking_input() -> str:
                    try:
                        ch = _read_keypress_sync("Select an option: ")
                        return '0' if _is_back_key(ch) else ch
                    except EOFError:
                        return "0"
                return await loop.run_in_executor(None, _blocking_input)

            first_entry = True
            while True:
                choice = await _read_settings_choice()
                # Auto-open Categories on first entry when fresh
                if first_entry and _is_settings_green():
                    choice = "5"
                    first_entry = False
                if choice == "1":
                    try:
                        fresh120 = _is_settings_green()
                        if not fresh120:
                            # Stale: do not query; keep UI gray until background refresh
                            print("Settings are stale (>120s). Waiting for background refresh...")
                            continue

                        # Helper spinner to indicate work during write/verify
                        async def _spinner(msg: str, stop_evt: asyncio.Event) -> None:
                            glyphs = ["|", "/", "-", "\\"]
                            i = 0
                            print(msg, end="", flush=True)
                            while not stop_evt.is_set():
                                print(f"\r{msg} {glyphs[i % len(glyphs)]}", end="", flush=True)
                                i += 1
                                await asyncio.sleep(0.2)
                            print(f"\r{msg} done ", flush=True)

                        # Load current snapshot from DB and list once
                        settings_busy = False
                        last_settings_change_ok = False
                        try:
                            pdict = _db_latest_settings(serial=selected_serial) or {}
                        except Exception:
                            pdict = {}

                        keys_sorted = sorted(pdict.keys())
                        index_map = {i + 1: k for i, k in enumerate(keys_sorted)}
                        print("\nSettings (all):")
                        lines = [f"  {i:3d}) {k}: {pdict[k]}" for i, k in enumerate(keys_sorted, start=1)]
                        _print_paginated(lines)

                        # Persist snapshot timestamp to align freshness
                        try:
                            _db_insert_settings(pdict, serial=selected_serial, ts=_dt.datetime.utcnow())
                            last_settings_full_read_ts = _dt.datetime.utcnow()
                            session_settings_updated = True
                        except Exception:
                            pass

                        # Edit loop without reprinting full list after changes
                        while True:
                            print("Keys: y=yes • n=no • b/ESC=back")
                            change = _prompt_yes_no("Would you like to change a setting?", default=False)
                            if not change:
                                break
                            sel_raw = input("Enter setting number (l=list, b=back, m=main): ").strip().lower()
                            if sel_raw in ('b', '\x1b'):
                                # Back to settings menu
                                break
                            if sel_raw == 'm':
                                # Jump to main menu by breaking out fully
                                change = False
                                break
                            if sel_raw == 'l':
                                print("\nSettings (all):")
                                lines = [f"  {i:3d}) {k}: {pdict[k]}" for i, k in enumerate(keys_sorted, start=1)]
                                _print_paginated(lines)
                                continue
                            try:
                                sel_idx = int(sel_raw)
                            except Exception:
                                sel_idx = -1
                            if sel_idx not in index_map:
                                print("Invalid setting number.")
                                continue

                            sel_key = index_map[sel_idx]
                            current_val = pdict.get(sel_key)
                            print(f"Selected: {sel_key} (current value: {current_val})")
                            print("Keys: Enter=submit • b/ESC=cancel")
                            new_val = input("Enter new value: ").strip()
                            if new_val in ('b', '\x1b'):
                                print("Cancelled. No change applied.")
                                continue

                            # Perform write under lock; show spinner; keep submenu gray
                            settings_busy = True
                            stop_evt = asyncio.Event()
                            spin_task = asyncio.create_task(_spinner("Applying and verifying change...", stop_evt))
                            try:
                                async with settings_sync_lock:
                                    ok = False
                                    try:
                                        ok = await asyncio.wait_for(
                                            api.write_setting_async(sel_key, new_val), timeout=60
                                        )
                                    except asyncio.TimeoutError:
                                        print("\nTimed out while writing setting.")
                                        ok = False
                                    except EG4APIError as e:
                                        print(f"\nAPI error while writing setting: {e}")
                                        ok = False

                                    # Re-read to verify
                                    verify_ok = False
                                    pdict2 = pdict
                                    if ok:
                                        try:
                                            params2 = await asyncio.wait_for(api.read_settings_async(), timeout=120)
                                            pdict2 = getattr(params2, "to_dict", lambda: {})()
                                            pdict2 = {k: v for k, v in pdict2.items() if k not in {"success"}}
                                            if sel_key in pdict2 and str(pdict2[sel_key]) == str(new_val):
                                                verify_ok = True
                                                try:
                                                    _db_insert_settings(pdict2, serial=selected_serial, ts=_dt.datetime.utcnow())
                                                    last_settings_full_read_ts = _dt.datetime.utcnow()
                                                    session_settings_updated = True
                                                except Exception:
                                                    pass
                                        except Exception as e:
                                            print(f"\nFailed to verify setting change: {e}")
                                    last_settings_change_ok = verify_ok
                                    if verify_ok:
                                        pdict = pdict2  # keep local snapshot current
                                        # Update displayed value for subsequent references
                                        keys_sorted = sorted(pdict.keys())
                                        index_map = {i + 1: k for i, k in enumerate(keys_sorted)}
                                    else:
                                        # Explain failure and allow user to try again without re-listing
                                        print("\nChange could not be verified. It may have been overridden or is invalid.")
                            finally:
                                stop_evt.set()
                                try:
                                    await spin_task
                                except Exception:
                                    pass
                                settings_busy = False

                            if last_settings_change_ok:
                                print("\nSetting updated and verified.")
                            # Loop continues to ask for another change, without reprinting the full list
                    except asyncio.TimeoutError:
                        print("Timed out while fetching settings.")
                    except EG4APIError as e:
                        print(f"API error: {e}")
                elif choice == "2":
                    if not _is_settings_green():
                        print("Settings are stale (>120s). Waiting for background refresh...")
                    else:
                        print("Quick settings temporarily unavailable in this build.")
                elif choice == "3":
                    if not _is_settings_green():
                        print("Settings are stale (>120s). Waiting for background refresh...")
                    else:
                        print("Settings raw/debug temporarily unavailable in this build.")
                elif choice == "4":
                    # Essentials view: list from DB when fresh; no edits here
                    if not _is_settings_green():
                        print("Settings are stale (>120s). Waiting for background refresh...")
                    else:
                        try:
                            sdict = _db_latest_settings(serial=selected_serial) or {}
                        except Exception:
                            sdict = {}
                        items = get_essentials(sdict)
                        print("\nEssentials:")
                        if not items:
                            print("  (no essentials found in snapshot)")
                        else:
                            for k, v in items:
                                print(f"  {k}: {v}")
                elif choice == "5":
                    # Categories view: two-pane style, now supports staging edits and saving
                    if not _is_settings_green():
                        print("Settings are stale (>120s). Waiting for background sync...")
                    else:
                        async def _categories_view() -> Optional[str]:
                            nonlocal last_settings_full_read_ts, session_settings_updated, settings_busy
                            # Load snapshot
                            try:
                                snap = _db_latest_settings(serial=selected_serial) or {}
                            except Exception:
                                snap = {}
                            staged: Dict[str, str] = {}
                            cats = categorize_settings(snap)
                            # Inject Essentials pseudo-category at top
                            essentials = get_essentials(snap)
                            if essentials:
                                cats = {"Essentials": essentials, **cats}

                            names = list(cats.keys())
                            sel = names[0] if names else None
                            filter_text = ""
                            while True:
                                now_txt = _denver_now_str()
                                last_txt = _fmt_denver_from_utc(last_settings_full_read_ts)
                                fresh120 = _is_settings_green()
                                color_prefix = _GRAY if (settings_busy or not fresh120) else _GREEN
                                color_suffix = _RESET if (settings_busy or not fresh120 or color_prefix) else ""
                                print(f"\n[{now_txt}]  Last settings full read: {last_txt}  |  Sync: {_sync_status_line()}")
                                print(f"\n{color_prefix}Categories{color_suffix} (number, '/text' filter, 'r' refresh, 'e' edit, 's' save, 'p' preview, 'c' clear, 'd' diag, 'b' back, 'm' main, 'q' quit, 'a' apply):")
                                # Apply filter to category names for display
                                fnames = [n for n in names if (filter_text.lower() in n.lower())] if filter_text else names
                                for i, n in enumerate(fnames[:9], start=1):
                                    count = len(cats.get(n, []))
                                    mark = "*" if n == sel else " "
                                    print(f" {mark} {i}) {n} ({count})")
                                # Right pane: selected category items (trim to first 20 for readability)
                                if sel and sel in cats:
                                    print(f"\n{color_prefix}{sel}{color_suffix}:")
                                    items = cats[sel]
                                    # Paginate items 20 at a time, waiting for keypress to advance
                                    page_size = 20
                                    total = len(items)
                                    start_idx = 0
                                    line_no = 1
                                    while start_idx < total:
                                        end_idx = min(start_idx + page_size, total)
                                        for j in range(start_idx, end_idx):
                                            k, v = items[j]
                                            print(f"  {line_no:2d}. {k}: {v}")
                                            line_no += 1
                                        if end_idx >= total:
                                            break
                                        remaining = total - end_idx
                                        key = _read_keypress_sync(f"-- {remaining} more -- press space to continue, any key to stop -- ")
                                        if key == ' ':
                                            start_idx = end_idx
                                            continue
                                        else:
                                            break

                                # Show staged summary and legend near the prompt
                                if staged:
                                    try:
                                        preview = "; ".join([f"{k}:{snap.get(k)}→{v}" for k,v in list(staged.items())[:3]])
                                        more = " …" if len(staged) > 3 else ""
                                        print(f"Staged ({len(staged)}): {preview}{more}")
                                    except Exception:
                                        pass
                                print("\nKeys: 1-9 select • r=Refresh • e=Edit • s=Save • p=Preview • c=Clear • d=Diag • a=Apply • b/ESC=Back • m=Main • q=Quit • /=Filter")
                                # Read input (single key where possible)
                                try:
                                    ch = _read_keypress_sync("cat> [1-9 a r d b m q /]: ")
                                except EOFError:
                                    break
                                raw = (ch or '').strip()
                                if not raw:
                                    continue
                                if raw.lower() in ('q', 'b'):
                                    # Back to settings submenu
                                    break
                                if raw.lower() == 'm':
                                    # Return signal to jump to main menu
                                    return "main"
                                if raw.lower() == 'r':
                                    # Manual refresh
                                    try:
                                        async with settings_sync_lock:
                                            settings_busy = True
                                            print("Refreshing now...")
                                            params = await asyncio.wait_for(api.read_settings_async(), timeout=120)
                                            pd = getattr(params, "to_dict", lambda: {})()
                                            pd = {k: v for k, v in pd.items() if k not in {"success"}}
                                            try:
                                                _db_insert_settings(pd, serial=selected_serial, ts=_dt.datetime.utcnow())
                                                last_settings_full_read_ts = _dt.datetime.utcnow()
                                                session_settings_updated = True
                                            except Exception:
                                                pass
                                    except Exception as e:
                                        print(f"Refresh error: {e}")
                                    finally:
                                        settings_busy = False
                                    # Reload snapshot and categories after refresh
                                    try:
                                        snap = _db_latest_settings(serial=selected_serial) or {}
                                    except Exception:
                                        snap = {}
                                    cats = categorize_settings(snap)
                                    essentials = get_essentials(snap)
                                    if essentials:
                                        cats = {"Essentials": essentials, **cats}
                                    names = list(cats.keys())
                                    if sel not in cats and names:
                                        sel = names[0]
                                    continue
                                if raw.lower() == 'e':
                                    # Edit a setting in the selected category
                                    if not sel or sel not in cats:
                                        print("Select a category first.")
                                        continue
                                    items = cats[sel]
                                    try:
                                        pick = input("enter item number to stage: ").strip()
                                        pi = int(pick)
                                    except Exception:
                                        print("Invalid number.")
                                        continue
                                    if not (1 <= pi <= len(items)):
                                        print("Out of range.")
                                        continue
                                    key = items[pi-1][0]
                                    ov = snap.get(key)
                                    print(f"Selected: {key} (current value: {ov})")
                                    nv = input("enter new value: ").strip()
                                    if nv:
                                        staged[key] = nv
                                        print(f"Staged: {key}: {ov} -> {nv}")
                                    continue
                                if raw.lower() == 'p':
                                    print("\nStaged changes:")
                                    if not staged:
                                        print("  (none)")
                                    else:
                                        for i,(k,v) in enumerate(staged.items(), start=1):
                                            print(f"  {i:2d}. {k}: {snap.get(k)} -> {v}")
                                    continue
                                if raw.lower() == 'c':
                                    staged.clear()
                                    print("Cleared staged changes.")
                                    continue
                                if raw.lower() == 's':
                                    # Save staged set to JSON
                                    try:
                                        import json as _json
                                        os.makedirs('data', exist_ok=True)
                                        payload = {
                                            'serial': selected_serial,
                                            'baseline_ts': last_settings_full_read_ts.isoformat() if last_settings_full_read_ts else None,
                                            'created_ts': _dt.datetime.utcnow().isoformat() + 'Z',
                                            'staged': [ { 'key': k, 'old': snap.get(k), 'new': v } for k,v in staged.items() ],
                                        }
                                        path = os.path.join('data', 'staged_edits.json')
                                        with open(path, 'w', encoding='utf-8') as f:
                                            _json.dump(payload, f, ensure_ascii=False, indent=2)
                                        print(f"Saved to {path}")
                                    except Exception as e:
                                        print(f"Save failed: {e}")
                                    continue
                                if raw.lower() == 'a':
                                    # Apply staged changes, then verify (drift guard disabled per testing request)
                                    if not staged:
                                        print("No staged changes to apply.")
                                        continue
                                    settings_busy = True
                                    start_ts = _dt.datetime.utcnow()
                                    stop_evt = asyncio.Event()
                                    async def _progress():
                                        glyphs = ['|','/','-','\\']
                                        i = 0
                                        total = len(staged)
                                        while not stop_evt.is_set():
                                            try:
                                                elapsed = int((_dt.datetime.utcnow() - start_ts).total_seconds())
                                            except Exception:
                                                elapsed = 0
                                            msg = f"Applying {total} change(s)... {glyphs[i%4]} {elapsed}s"
                                            print(f"\r{msg}", end="", flush=True)
                                            i += 1
                                            await asyncio.sleep(0.2)
                                        try:
                                            elapsed = int((_dt.datetime.utcnow() - start_ts).total_seconds())
                                        except Exception:
                                            elapsed = 0
                                        print(f"\rApplying completed in {elapsed}s".ljust(60))
                                    prog_task = asyncio.create_task(_progress())
                                    try:
                                        # Perform writes
                                        write_results = {}
                                        try:
                                            async with settings_sync_lock:
                                                i = 0
                                                total = len(staged)
                                                for k, v in staged.items():
                                                    i += 1
                                                    ok = False
                                                    # brief status line per key (non-blocking spinner stays on top)
                                                    print(f"\nWriting {i}/{total}: {k} -> {v}")
                                                    try:
                                                        ok = await asyncio.wait_for(api.write_setting_async(k, v), timeout=60)
                                                    except Exception:
                                                        ok = False
                                                    write_results[k] = ok
                                        except Exception as e:
                                            print(f"\nApply error during writes: {e}")
                                            continue

                                        # Re-read to verify
                                        snap2 = {}
                                        verified_all = False
                                        for _attempt in range(1, 4):
                                            try:
                                                async with settings_sync_lock:
                                                    params2 = await asyncio.wait_for(api.read_settings_async(), timeout=120)
                                                    _tmp = getattr(params2, "to_dict", lambda: {})()
                                                    snap2 = {k: v for k, v in _tmp.items() if k not in {"success"}}
                                                    try:
                                                        _db_insert_settings(snap2, serial=selected_serial, ts=_dt.datetime.utcnow())
                                                        last_settings_full_read_ts = _dt.datetime.utcnow()
                                                        session_settings_updated = True
                                                    except Exception:
                                                        pass
                                            except Exception as e:
                                                # keep trying
                                                snap2 = {}
                                            # Check if all staged match in this snapshot
                                            if snap2 and all(str(snap2.get(k)) == str(v) for k, v in staged.items()):
                                                verified_all = True
                                                break
                                            # Delay before next verify attempt
                                            try:
                                                await asyncio.sleep(1 * _attempt)
                                            except Exception:
                                                pass
                                        # Stop progress and report
                                        stop_evt.set()
                                        try:
                                            await prog_task
                                        except Exception:
                                            pass
                                        print("\nApply results:")
                                        remaining = {}
                                        for k, desired in staged.items():
                                            actual = snap2.get(k)
                                            if str(actual) == str(desired):
                                                print(f"  OK  {k}: {actual}")
                                            else:
                                                print(f"  FAIL {k}: actual={actual} expected={desired}")
                                                remaining[k] = desired
                                        staged.clear()
                                        staged.update(remaining)
                                        # Refresh local snapshot for UI continuity
                                        snap = snap2 or snap
                                        cats = categorize_settings(snap)
                                        essentials = get_essentials(snap)
                                        if essentials:
                                            cats = {"Essentials": essentials, **cats}
                                        names = list(cats.keys())
                                    finally:
                                        settings_busy = False
                                    continue
                                if raw.lower() == 'd':
                                    _print_diagnostics()
                                    continue
                                if raw == '/':
                                    # Prompt for filter text (line input)
                                    print("Keys: Enter=apply • b/ESC=cancel")
                                    try:
                                        f = input("filter: ")
                                    except EOFError:
                                        f = ''
                                    filter_text = (f or '').strip()
                                    continue
                                # Numeric selection 1-9
                                try:
                                    nsel = int(raw)
                                    idxmap = [n for n in names if (filter_text.lower() in n.lower())] if filter_text else names
                                    if 1 <= nsel <= min(9, len(idxmap)):
                                        sel = idxmap[nsel - 1]
                                except ValueError:
                                    # Ignore
                                    pass

                        res = await _categories_view()
                        if res == "main":
                            # Exit the settings submenu to return to main menu
                            break

                elif choice == "0":
                    break
                elif choice in ("d", "D"):
                    _print_diagnostics()
                else:
                    print("Invalid selection. Please choose 0-5.")

        while True:
            choice = await _read_choice_with_refresh()
            if choice == "1":
                # Runtime
                try:
                    runtime = await api.get_inverter_runtime_async()
                    rdict = getattr(runtime, "to_dict", lambda: {})()
                    print("\nRuntime:")
                    lines = [f"  {k}: {rdict[k]}" for k in sorted(rdict.keys())]
                    _print_paginated(lines)
                except EG4APIError as e:
                    print(f"API error: {e}")
            elif choice == "2":
                # Energy
                try:
                    energy = await api.get_inverter_energy_async()
                    edict = getattr(energy, "to_dict", lambda: {})()
                    print("\nEnergy:")
                    lines = [f"  {k}: {edict[k]}" for k in sorted(edict.keys())]
                    _print_paginated(lines)
                except EG4APIError as e:
                    print(f"API error: {e}")
            elif choice == "3":
                # Battery
                try:
                    battery = await api.get_inverter_battery_async()
                    bdict = getattr(battery, "to_dict", lambda: {})()

                    # SOC summary
                    overall_soc = None
                    try:
                        rc = getattr(battery, "remainCapacity", None)
                        fc = getattr(battery, "fullCapacity", None)
                        if rc is not None and fc:
                            overall_soc = (float(rc) / float(fc)) * 100.0
                    except Exception:
                        overall_soc = None

                    print("\nBattery summary:")
                    lines = []
                    if overall_soc is not None:
                        lines.append(f"  Overall SOC: {overall_soc:.1f}%")
                    for k in sorted(k for k in bdict.keys() if k != "battery_units"):
                        lines.append(f"  {k}: {bdict[k]}")
                    units = bdict.get("battery_units", []) or []
                    if units:
                        lines.append("")
                        lines.append("  Battery units:")
                        for u in units:
                            lines.append("    - Unit:")
                            for k in sorted(u.keys()):
                                lines.append(f"        {k}: {u[k]}")
                    _print_paginated(lines)
                except EG4APIError as e:
                    print(f"API error: {e}")
            elif choice == "4":
                if not _is_settings_green():
                    print("Settings not ready. Please wait for a recent background sync (<=10 min).")
                else:
                    await _settings_submenu()
            elif choice == "5":
                # All datasets concurrently
                print("Fetching all datasets (this may take a bit)...")
                tasks = [
                    asyncio.wait_for(api.get_inverter_runtime_async(), timeout=45),
                    asyncio.wait_for(api.get_inverter_energy_async(), timeout=45),
                    asyncio.wait_for(api.get_inverter_battery_async(), timeout=45),
                ]
                results = await asyncio.gather(*tasks, return_exceptions=True)
                runtime, energy, battery = results

                def safe_to_dict(obj):
                    return getattr(obj, "to_dict", lambda: {})() if not isinstance(obj, Exception) and obj else {}

                rdict = safe_to_dict(runtime)
                if rdict:
                    print("\nRuntime:")
                    _print_paginated([f"  {k}: {rdict[k]}" for k in sorted(rdict.keys())])
                elif isinstance(runtime, Exception):
                    print(f"Runtime fetch failed: {runtime}")

                edict = safe_to_dict(energy)
                if edict:
                    print("\nEnergy:")
                    _print_paginated([f"  {k}: {edict[k]}" for k in sorted(edict.keys())])
                elif isinstance(energy, Exception):
                    print(f"Energy fetch failed: {energy}")

                bdict = safe_to_dict(battery)
                if bdict:
                    print("\nBattery:")
                    blines = [f"  {k}: {bdict[k]}" for k in sorted(k for k in bdict.keys() if k != "battery_units")]
                    units = bdict.get("battery_units", []) or []
                    if units:
                        blines.append("  units:")
                        for u in units:
                            blines.append("    - Unit:")
                            for k in sorted(u.keys()):
                                blines.append(f"        {k}: {u[k]}")
                    _print_paginated(blines)
                elif isinstance(battery, Exception):
                    print(f"Battery fetch failed: {battery}")
            elif choice == "0":
                break
            elif choice in ("d", "D"):
                _print_diagnostics()
            else:
                print("Invalid selection. Please choose 0-5.")
    except KeyboardInterrupt:
        print("\nCancelled by user.")
        return 130
    finally:
        try:
            if 'bg_task' in locals() and bg_task:
                bg_task.cancel()
                try:
                    await bg_task
                except asyncio.CancelledError:
                    pass
        finally:
            await api.close()

    return 0


def main() -> None:
    raise SystemExit(asyncio.run(run()))
