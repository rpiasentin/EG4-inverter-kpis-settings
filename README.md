# Inverter App (EG4) — CLI + Web UI

This repository provides a Python client and tools for EG4 inverters, including:
- Asynchronous API client (login, runtime/energy/battery, settings read/write)
- Interactive terminal CLI for setup and settings
- FastAPI web UI with dashboard (dual-axis chart), diagnostics, and settings editor
- SQLite backend for samples and settings history

Vendored client source: `src/eg4_inverter_api` (based on https://github.com/twistedroutes/eg4_inverter_api)

Quick usage example (client-only):

```python
from eg4_inverter_api import EG4InverterAPI, EG4AuthError, EG4APIError

api = EG4InverterAPI("<username>", "<password>")

import asyncio

async def main():
    await api.login()
    # pick an inverter from the returned list
    inverters = api.get_inverters()
    api.set_selected_inverter(inverterIndex=0)

    runtime = await api.get_inverter_runtime_async()
    print(runtime)

    await api.close()

asyncio.run(main())
```

Note: You must provide a valid inverter serial number via `set_selected_inverter` before calling data endpoints.

Web UI (recommended)
- Prereqs: Python 3.9+, macOS/Linux; internet access to EG4 cloud.
- Create a virtualenv and install deps:
  - `make venv`
  - `make deps`
- Run web + background collector together:
  - `EG4_ENV_PATH="$(pwd)/.env.local" make web`
  - Open `http://localhost:8000`
  - First run: use the Setup page to save credentials (written to `.env.local`). Then select your inverter and go to the Dashboard.
- Web features:
  - Dashboard: choose metrics for left/right axes (defaults: left=vpv1, right=INPUT_BATTERY_VOLTAGE). Auto-refreshes when new samples arrive (every 60s).
  - Settings: single apply or staged batch apply with verification; refresh baseline; save staged JSON.
  - Diagnostics: health JSON/page; coverage metrics; diff of last two settings snapshots; filters (all/common), noisy toggle, pagination.

Run the example (optional)
- Install deps: `pip install -r requirements.txt`
- Prepare env with: `EG4_USERNAME`, `EG4_PASSWORD`, optional `EG4_SERIAL_NUMBER` (prefer `.env.local`)
- Run: `python examples/check_eg4.py`

Interactive CLI (dev)
- Run from repo root: `make cli` (or `PYTHONPATH=src .venv/bin/python -m eg4_inverter_api.cli`).
- First run prompts for username/password and saves them to `.env`, then lets you pick an inverter.
- Main menu options:
  - `1) Runtime` — prints inverter runtime (paged when long)
  - `2) Energy` — prints energy metrics (paged when long)
  - `3) Battery` — prints battery summary and units (paged when long)
  - `4) Settings` — opens the Settings submenu (gated; see below)
  - `5) All` — prints runtime, energy, and battery together
  - `0) Quit`
  - `d` — Diagnostics (sync details: last ok age, next ETA, last error)
- Live banner: shows local time and sync status.
- Background task: reads full settings on a schedule and writes to the DB.
  - Status shows in the banner (e.g., “reading (…)”, “ok (row …)”, “timeout; retrying”).
  - The `Settings` menu entry turns green after a successful full settings update in the current session and while the last full read is fresh.
- Settings (fresh): opens Categories directly, or select `5) Categories (view/edit)`
  - Browse categories (1–9), list items, use `e` to edit by item number
  - Stage changes (old → new), `p` preview, `s` save (JSON), `c` clear, `/` filter, `r` refresh baseline
  - `a` Apply: writes staged changes (shows spinner + elapsed and per-key progress), then re-reads and verifies each (with small retries); prints per-setting OK/FAIL and keeps failures staged
  - One-line staged summary appears above the legend; lists page when long
  - `d` diagnostics; `b`/Esc back; `m` main; `q` quit

Environment & secrets
- Do not commit secrets. This repo ignores `.env`, `.env.local`, and similar.
- Template: `.env.example`. For local dev, copy to `.env.local` and edit.
- The CLI and Web prefer `.env.local` by default. To use a custom path, set `EG4_ENV_PATH` to an absolute file path.
- For production/systemd, store secrets at `/etc/inverter-app/.env` and configure units to read it via `EnvironmentFile=`.

CLI navigation shortcuts
- Single keypress menus (no Enter needed): digits select; `b`/Esc back; `d` diagnostics.
- Lists page automatically: press Space to continue; any other key to stop.
- Legends are printed on each screen to summarize available keys.

Installable console entry
- Install in editable mode: `pip install -e .`
- Then run globally: `eg4-setup`
- When installed, `.env` is written in the current directory by default; in editable installs it saves to the repo root.

Makefile targets
- Uses a local virtualenv at `.venv`, created automatically.
- Create venv: `make venv`
- Install deps: `make deps`
- Install package (editable, in venv): `make install`
- Run interactive setup + SOC: `make setup`
- Run example script: `make example`
- Run CLI via module (no PATH issues): `make cli`
- Initialize backend DB: `make backend-init` (or alias `make db-init`)
- DB helpers: `make db-clean` (remove local DB), `make db-reinit` (clean + init), `make db-status` (print URL/path/existence), `make pre-merge-db-clean`
- Run 5-minute collector test: `make collect5` (collects 5 rows at 60s)
- Count rows in DB: `make count`
- Show last 5 samples (CSV): `make show5`
- Show keys for latest sample: `make show5-keys`
- Run web UI + collector together: `EG4_ENV_PATH="$(pwd)/.env.local" make web`
- Run web UI only: `EG4_ENV_PATH="$(pwd)/.env.local" make web-only`
- Run infinite collector only (60s): `EG4_ENV_PATH="$(pwd)/.env.local" make collector`

Backend (SQLite) overview
- DB file defaults to `/data/eg4.db` (container) or `./data/eg4.db` (local).
- Configure via env: `EG4_DB_PATH` or `EG4_DB_DIR` + `EG4_DB_FILENAME`.
- Table `samples`: one row per minute with combined JSON columns `runtime`, `energy`, `battery`.
- Table `settings_history`: full settings snapshots written by the CLI and background task.

Time zones
- Display uses system local time; ensure Python 3.9+.

Environment variables
- `EG4_USERNAME`: Your EG4 monitor username.
- `EG4_PASSWORD`: Your EG4 monitor password.
- `EG4_SERIAL_NUMBER` (optional): Inverter serial to select by default. If unset, CLI prompts to choose.
- `EG4_BASE_URL` (optional): API base URL. Default `https://monitor.eg4electronics.com`.
- `EG4_DISABLE_VERIFY_SSL` (optional): Set to `1` to disable SSL verify (for testing only).
- `EG4_DB_PATH` (optional): Full path to SQLite DB file.
- `EG4_DB_DIR` + `EG4_DB_FILENAME` (optional): Directory and filename used if `EG4_DB_PATH` is not set. Defaults to `./data/eg4.db` locally.

Example `.env.local`
```
EG4_USERNAME=you@example.com
EG4_PASSWORD=supersecret
EG4_SERIAL_NUMBER=SN123456789
EG4_BASE_URL=https://monitor.eg4electronics.com
# DB picks ./data/eg4.db by default; override as needed:
# EG4_DB_PATH=/absolute/path/to/eg4.db
```

Systemd deployment (Linux/Raspberry Pi)
- Place secrets in `/etc/inverter-app/.env` (root-readable). Do not store secrets in the repo.
- Install units: `make services-install` (requires sudo)
- Enable services: `sudo systemctl enable inverter-web.service inverter-collector.service`
- Start services: `sudo systemctl start inverter-web.service inverter-collector.service`
- Status: `sudo systemctl status inverter-web.service inverter-collector.service --no-pager`
- Browse: `http://<pi-ip>:8000`

Troubleshooting
- Web won’t start: ensure `EG4_ENV_PATH` points to a readable file with EG4 credentials.
- Collector not writing rows: check DB path permissions (`make db-status`), network, and credentials.
- Diagnostics All vs Common show identical lists: coverage shows added=0/removed=0 — both views share the same key set.
- Settings apply fails: verify the key/value, then try Refresh baseline and re-apply.

Project status
- Web UI: dashboard with selectable axes, diagnostics (health + diffs), settings editor with verification.
- CLI: interactive menus, diagnostics, and settings helpers.
- Backend: SQLite storage, collector, and settings sync helpers.
