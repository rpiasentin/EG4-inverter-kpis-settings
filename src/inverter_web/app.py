#!/usr/bin/env python3
"""Minimal FastAPI app providing inverter data APIs and a simple dashboard.

Endpoints:
- GET / -> static index
- GET /api/runtime, /api/energy, /api/battery -> latest data (try live, fallback to DB)
- GET /api/history/pv?limit=N -> last N samples with vpv1..vpv4 and ts
"""

import os
import json
import datetime as dt
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request, Form, Query
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi import Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from eg4_inverter_api import EG4InverterAPI
from eg4_inverter_api.exceptions import EG4APIError, EG4AuthError
from eg4_inverter_api.backend.db import (
    latest_samples,
    create_all,
    latest_settings as _db_latest_settings,
    insert_settings as _db_insert_settings,
    latest_settings_ts as _db_latest_settings_ts,
    count_samples as _db_count_samples,
    settings_history as _db_settings_history,
    get_config as _db_get_config,
    set_credentials as _db_set_credentials,
    set_serial as _db_set_serial,
)
from eg4_inverter_api.settings_categories import categorize_settings as _categorize_settings, get_essentials as _get_essentials
from eg4_inverter_api.backend.collector import collect_once as _collect_once
try:
    from dotenv import load_dotenv as _load_dotenv  # type: ignore
except Exception:
    def _load_dotenv(*args, **kwargs):
        return None

app = FastAPI(title="Inverter Web")

static_dir = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=static_dir), name="static")
templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), "templates"))


@app.on_event("startup")
async def _startup_init() -> None:
    """Ensure DB schema exists before handling requests."""
    try:
        create_all()
    except Exception:
        pass


@app.get("/favicon.ico")
async def _favicon() -> Response:
    # Avoid noisy 404s; can be replaced with a real favicon later
    return Response(status_code=204)

# In-app state for settings coordination and staging
try:
    import asyncio as _asyncio
    app.state.settings_lock = _asyncio.Lock()
    app.state.staged = []  # list of {key, old, new}
    app.state.collector_task = None
except Exception:
    app.state.settings_lock = None
    app.state.staged = []
    app.state.collector_task = None


def _env(key: str, default: Optional[str] = None) -> Optional[str]:
    return os.getenv(key, default)


async def _get_api(timeout: int = 30) -> Optional[EG4InverterAPI]:
    # Prefer DB-stored credentials to avoid file path dependencies
    try:
        cfg = _db_get_config()
    except Exception:
        cfg = {"username": None, "password": None, "base_url": None, "serial": None}
    username = cfg.get("username") or _env("EG4_USERNAME")
    password = cfg.get("password") or _env("EG4_PASSWORD")
    base_url = cfg.get("base_url") or _env("EG4_BASE_URL")
    serial = cfg.get("serial") or _env("EG4_SERIAL_NUMBER")
    if not username or not password:
        return None
    api = EG4InverterAPI(username, password, base_url=base_url, timeout_seconds=timeout)
    # Attempt login; retry once with ignore_ssl=True on failure
    try:
        await api.login(ignore_ssl=False)
    except Exception:
        try:
            await api.login(ignore_ssl=True)
        except Exception:
            try:
                await api.close()
            except Exception:
                pass
            return None
    invs = api.get_inverters()
    if not invs:
        await api.close()
        return None
    if serial:
        try:
            api.set_selected_inverter(serialNum=serial)
        except Exception:
            # fallback to first
            api.set_selected_inverter(inverterIndex=0)
    else:
        api.set_selected_inverter(inverterIndex=0)
    return api


async def _start_collector_if_ready(interval: int = 60) -> None:
    """Start a background collector loop after credentials and inverter are set."""
    # Avoid multiple loops
    task = getattr(app.state, "collector_task", None)
    if task and not task.done():
        return

    async def _loop():
        while True:
            api = await _get_api(timeout=30)
            if not api:
                await _asyncio.sleep(interval)
                continue
            try:
                # Ensure a selected inverter exists
                if not api.get_selected_inverter():
                    await _asyncio.sleep(interval)
                    continue
                try:
                    await _collect_once(api)
                except Exception:
                    pass
                await _asyncio.sleep(interval)
            finally:
                try:
                    await api.close()
                except Exception:
                    pass

    try:
        app.state.collector_task = _asyncio.create_task(_loop())
    except Exception:
        pass
    return None


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    # If credentials are not configured in DB, guide the user to setup
    cfg = {}
    try:
        cfg = _db_get_config()
    except Exception:
        cfg = {}
    if not (cfg.get("username") and cfg.get("password")):
        return RedirectResponse(url="/setup", status_code=303)
    path = os.path.join(static_dir, "index.html")
    with open(path, "r", encoding="utf-8") as f:
        return HTMLResponse(f.read())


# ---------- ENV HELPERS & SETUP ----------
def _detect_env_path() -> str:
    p = _env("EG4_ENV_PATH")
    if p:
        return p
    # Repo-root default, prefer .env.local
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    env_local = os.path.join(root, ".env.local")
    if os.path.exists(env_local):
        return env_local
    return env_local


def _load_env(path: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not os.path.exists(path):
        return out
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip()
    except Exception:
        pass
    return out


def _save_env(path: str, updates: Dict[str, str]) -> None:
    env = _load_env(path)
    env.update({k: v for k, v in updates.items() if v is not None})
    lines = [f"{k}={env[k]}" for k in sorted(env.keys())]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _latest_settings_dict(serial: Optional[str]) -> Dict[str, object]:
    try:
        d = _db_latest_settings(serial=serial)
        if isinstance(d, dict):
            # strip bookkeeping if any
            return {k: v for k, v in d.items() if k not in {"success"}}
    except Exception:
        pass
    return {}


# Default metric keys to offer when the DB has no samples yet
DEFAULT_HISTORY_KEYS: List[str] = [
    # Runtime PV/battery/flows
    "vpv1", "vpv2", "vpv3", "vpv4",
    "vBat", "consumptionPower", "gridLoadPower", "epsLoadPower",
    "ppv", "pCharge", "pDisCharge", "pToUser", "pToGrid",
    # A few energy/battery aggregates
    "todayYielding", "todayUsage", "todayCharging", "todayDischarging",
]


@app.get("/setup")
async def setup_get(request: Request):
    cur = _db_get_config()
    return templates.TemplateResponse("setup.html", {"request": request, "env": cur})


@app.post("/setup")
async def setup_post(
    request: Request,
    EG4_USERNAME: str = Form(""),
    EG4_PASSWORD: str = Form(""),
    EG4_BASE_URL: str = Form("https://monitor.eg4electronics.com"),
):
    # Save credentials to DB and validate once
    _db_set_credentials(EG4_USERNAME.strip(), EG4_PASSWORD.strip(), EG4_BASE_URL.strip())
    # Try validate with/without SSL verify
    try:
        api = EG4InverterAPI(EG4_USERNAME.strip(), EG4_PASSWORD.strip(), base_url=EG4_BASE_URL.strip(), timeout_seconds=30)
        try:
            await api.login(ignore_ssl=False)
        except Exception:
            await api.login(ignore_ssl=True)
        invs = api.get_inverters() or []
        try:
            await api.close()
        except Exception:
            pass
        # Render inverters page directly on success (avoid redirect loop)
        sel = _db_get_config().get("serial")
        return templates.TemplateResponse("inverters.html", {"request": request, "inverters": invs, "selected": sel})
    except Exception as e:
        # Render setup again with an error message
        cur = _db_get_config()
        msg = f"Login failed: {e}"
        return templates.TemplateResponse("setup.html", {"request": request, "env": cur, "error": msg})


@app.get("/inverters")
async def inverters_get(request: Request):
    api = await _get_api(timeout=30)
    if not api:
        # Could not login; render setup with an inline error instead of redirect loop
        cur = _db_get_config()
        return templates.TemplateResponse(
            "setup.html",
            {"request": request, "env": cur, "error": "Unable to login. Check credentials/network, then try again."},
        )
    invs = api.get_inverters() or []
    try:
        sel = _db_get_config().get("serial")
    except Exception:
        sel = None
    try:
        await api.close()
    except Exception:
        pass
    return templates.TemplateResponse("inverters.html", {"request": request, "inverters": invs, "selected": sel})


@app.post("/inverters/select")
async def inverters_select(request: Request, serial: str = Form("")):
    serial = (serial or "").strip()
    if not serial:
        # Missing selection: re-render the page with an error
        api = await _get_api(timeout=30)
        invs = api.get_inverters() if api else []
        return templates.TemplateResponse(
            "inverters.html",
            {"request": request, "inverters": invs, "selected": None, "error": "Please select an inverter."},
        )
    _db_set_serial(serial)
    # Kick off background collector now that credentials + serial are set
    await _start_collector_if_ready()
    return RedirectResponse(url="/", status_code=303)


@app.post("/inverters")
async def inverters_post(request: Request, serial: str = Form("")):
    # Accept legacy posts to /inverters and route to the selector handler
    return await inverters_select(request, serial=serial)


@app.get("/settings")
async def settings_get(request: Request, q: str = "", status: str = "", msg: str = ""):
    try:
        serial = _db_get_config().get("serial")
    except Exception:
        serial = None
    settings_map = _latest_settings_dict(serial)
    categorized = _categorize_settings(settings_map) if settings_map else {}
    essentials = _get_essentials(settings_map) if settings_map else []
    staged = getattr(app.state, "staged", [])
    last_ts = _db_latest_settings_ts(serial=serial)
    return templates.TemplateResponse(
        "settings.html",
        {
            "request": request,
            "settings": settings_map,
            "categorized": categorized,
            "essentials": essentials,
            "query": q,
            "status": status,
            "msg": msg,
            "staged": staged,
            "last_ts": last_ts.isoformat() + "Z" if last_ts else "never",
        },
    )


@app.post("/settings/apply")
async def settings_apply(request: Request, key: str = Form(""), value: str = Form("")):
    key = (key or "").strip()
    value = (value or "").strip()
    if not key:
        return RedirectResponse(url="/settings?status=error&msg=Missing+key", status_code=303)
    api = await _get_api(timeout=60)
    if not api:
        return RedirectResponse(url="/setup", status_code=303)
    # Serialize apply
    lock = getattr(app.state, "settings_lock", None)
    try:
        if lock is not None:
            await lock.acquire()
        ok = False
        try:
            ok = await api.write_setting_async(key, value)
        except Exception as e:
            await api.close()
            return RedirectResponse(url=f"/settings?status=error&msg={str(e).replace(' ','+')}", status_code=303)
        # Verify by full re-read and save snapshot to DB
        verified = False
        try:
            params2 = await api.read_settings_async()
            pdict2 = getattr(params2, "to_dict", lambda: {})()
            pdict2 = {k: v for k, v in pdict2.items() if k not in {"success"}}
            _db_insert_settings(pdict2, serial=getattr(api.get_selected_inverter(), "serialNum", None))
            if key in pdict2 and str(pdict2[key]) == str(value):
                verified = True
        except Exception:
            verified = False
        finally:
            await api.close()
        if ok and verified:
            return RedirectResponse(url="/settings?status=ok&msg=Setting+applied+and+verified", status_code=303)
        elif ok and not verified:
            return RedirectResponse(url="/settings?status=warn&msg=Applied+but+verification+failed", status_code=303)
        else:
            return RedirectResponse(url="/settings?status=error&msg=Apply+failed", status_code=303)
    finally:
        if lock is not None and lock.locked():
            lock.release()


def _safe_to_dict(obj: Any) -> Dict[str, Any]:
    return getattr(obj, "to_dict", lambda: {})() if obj else {}


@app.get("/api/runtime")
async def api_runtime() -> Dict[str, Any]:
    create_all()
    api = await _get_api(timeout=20)
    if api:
        try:
            data = await api.get_inverter_runtime_async()
            await api.close()
            return _safe_to_dict(data)
        except Exception:
            try:
                await api.close()
            except Exception:
                pass
    # Fallback to latest DB row
    rows = latest_samples(1)
    if not rows:
        raise HTTPException(status_code=503, detail="No data available")
    try:
        return json.loads(rows[0].get("runtime") or "{}")
    except Exception:
        return {}


@app.get("/api/energy")
async def api_energy() -> Dict[str, Any]:
    create_all()
    api = await _get_api(timeout=20)
    if api:
        try:
            data = await api.get_inverter_energy_async()
            await api.close()
            return _safe_to_dict(data)
        except Exception:
            try:
                await api.close()
            except Exception:
                pass
    rows = latest_samples(1)
    if not rows:
        raise HTTPException(status_code=503, detail="No data available")
    try:
        return json.loads(rows[0].get("energy") or "{}")
    except Exception:
        return {}


@app.get("/api/battery")
async def api_battery() -> Dict[str, Any]:
    create_all()
    api = await _get_api(timeout=20)
    if api:
        try:
            data = await api.get_inverter_battery_async()
            await api.close()
            return _safe_to_dict(data)
        except Exception:
            try:
                await api.close()
            except Exception:
                pass
    rows = latest_samples(1)
    if not rows:
        raise HTTPException(status_code=503, detail="No data available")
    try:
        return json.loads(rows[0].get("battery") or "{}")
    except Exception:
        return {}


@app.get("/api/history/pv")
async def api_history_pv(limit: int = 60) -> Dict[str, List[Dict[str, Any]]]:
    create_all()
    rows = latest_samples(max(1, min(limit, 720)))
    out: List[Dict[str, Any]] = []
    for r in reversed(rows):  # oldest first
        try:
            runtime = json.loads(r.get("runtime") or "{}")
        except Exception:
            runtime = {}
        try:
            battery = json.loads(r.get("battery") or "{}")
        except Exception:
            battery = {}
        # Compute SOC if present
        soc_val = None
        try:
            rc = battery.get("remainCapacity")
            fc = battery.get("fullCapacity")
            if rc is not None and fc:
                soc_val = (float(rc) / float(fc)) * 100.0
        except Exception:
            soc_val = None
        item: Dict[str, Any] = {
            "ts": r.get("ts"),
            "vpv1": runtime.get("vpv1"),
            "vpv2": runtime.get("vpv2"),
            "vpv3": runtime.get("vpv3"),
            "vpv4": runtime.get("vpv4"),
            "soc": soc_val,
        }
        out.append(item)
    return {"points": out}


@app.get("/api/history/keys")
async def api_history_keys() -> Dict[str, List[str]]:
    # Scan several recent samples to build a robust union of keys
    rows = latest_samples(20)
    keys: set[str] = set()
    for r in rows:
        for col in ("runtime", "energy", "battery"):
            try:
                obj = json.loads(r.get(col) or "{}")
            except Exception:
                obj = {}
            if isinstance(obj, dict):
                keys.update(k for k in obj.keys() if isinstance(k, str))
    # Fallback to a reasonable default list when DB appears empty or keys missing
    if not keys:
        keys.update(DEFAULT_HISTORY_KEYS)
    # Add friendly aliases that map to runtime/battery fields
    keys.update({"INPUT_BATTERY_VOLTAGE", "input_battery_voltage"})
    return {"keys": sorted(keys)}


@app.get("/api/history/custom")
async def api_history_custom(left: str, right: str, limit: int = 60) -> Dict[str, List[Dict[str, Any]]]:
    # Map UI aliases to actual fields
    alias = {
        "input_battery_voltage": "vBat",
    }
    lfield = alias.get(left.lower(), left)
    rfield = alias.get(right.lower(), right)
    rows = latest_samples(max(1, min(limit, 720)))
    points: List[Dict[str, Any]] = []
    for r in reversed(rows):
        try:
            runtime = json.loads(r.get("runtime") or "{}")
        except Exception:
            runtime = {}
        try:
            energy = json.loads(r.get("energy") or "{}")
        except Exception:
            energy = {}
        try:
            battery = json.loads(r.get("battery") or "{}")
        except Exception:
            battery = {}
        # Combined lookup: runtime > battery > energy
        def lookup(k: str):
            if k in runtime:
                return runtime.get(k)
            if k in battery:
                return battery.get(k)
            return energy.get(k)
        points.append({
            "ts": r.get("ts"),
            "left": lookup(lfield),
            "right": lookup(rfield),
        })
    return {"points": points}


@app.get("/api/health")
async def api_health() -> JSONResponse:
    cfg = _db_get_config()
    serial = cfg.get("serial")
    base_url = cfg.get("base_url")
    samples = latest_samples(1)
    count = _db_count_samples()
    last_ts = samples[0].get("ts") if samples else None
    settings_ts = _db_latest_settings_ts(serial=serial)
    # Freshness (seconds)
    age_sample = None
    age_settings = None
    try:
        if last_ts:
            dt_last = dt.datetime.fromisoformat(str(last_ts))
            age_sample = (dt.datetime.utcnow() - dt_last).total_seconds()
    except Exception:
        age_sample = None
    try:
        if settings_ts:
            age_settings = (dt.datetime.utcnow() - settings_ts).total_seconds()
    except Exception:
        age_settings = None
    data = {
        "status": "ok",
        "base_url": base_url,
        "serial": serial,
        "samples": {
            "count": count,
            "last_ts": last_ts,
            "age_seconds": age_sample,
        },
        "settings": {
            "last_full_read": settings_ts.isoformat() + "Z" if settings_ts else None,
            "age_seconds": age_settings,
        },
    }
    return JSONResponse(data)


NOISY_KEYS = {"HOLD_TIME"}


@app.get("/diagnostics")
async def diagnostics_get(
    request: Request,
    show: str = Query("all", description="all|common"),
    noisy: str = Query("hide", description="hide|show"),
    page: int = Query(1, ge=1),
    per: int = Query(50, ge=10, le=500),
):
    serial = _env("EG4_SERIAL_NUMBER")
    base_url = _env("EG4_BASE_URL")
    samples = latest_samples(1)
    count = _db_count_samples()
    last_ts = samples[0].get("ts") if samples else None
    settings_ts = _db_latest_settings_ts(serial=serial)
    # Settings diffs (last two snapshots)
    hist = _db_settings_history(serial=serial, limit=2)
    changes: List[Dict[str, Any]] = []
    coverage = {"older_count": 0, "newer_count": 0, "common_count": 0, "added": 0, "removed": 0}
    if len(hist) >= 2:
        newer = hist[0]["settings"]
        older = hist[1]["settings"]
        newer_keys = set(newer.keys())
        older_keys = set(older.keys())
        union_keys = newer_keys | older_keys
        common_keys = newer_keys & older_keys
        coverage["older_count"] = len(older_keys)
        coverage["newer_count"] = len(newer_keys)
        coverage["common_count"] = len(common_keys)
        coverage["added"] = len(newer_keys - older_keys)
        coverage["removed"] = len(older_keys - newer_keys)
        # Choose key universe based on view
        keys = common_keys if show == "common" else union_keys
        # Apply noisy filter
        if noisy == "hide":
            keys = [k for k in keys if k not in NOISY_KEYS]
        else:
            keys = list(keys)
        for k in sorted(keys):
            ov = older.get(k)
            nv = newer.get(k)
            if str(ov) != str(nv):
                changes.append({
                    "key": k,
                    "prior": "[missing]" if ov is None else ov,
                    "new": "[missing]" if nv is None else nv,
                })
    # Pagination
    total = len(changes)
    start = (page - 1) * per
    end = start + per
    page_changes = changes[start:end]
    return templates.TemplateResponse(
        "diagnostics.html",
        {
            "request": request,
            "base_url": base_url,
            "serial": serial,
            "sample_count": count,
            "last_sample_ts": last_ts,
            "last_settings_ts": settings_ts.isoformat() + "Z" if settings_ts else None,
            "changes": page_changes,
            "total": total,
            "page": page,
            "per": per,
            "show": show,
            "noisy": noisy,
            "coverage": coverage,
        },
    )


@app.get("/api/samples/meta")
async def api_samples_meta() -> Dict[str, Any]:
    rows = latest_samples(1)
    cnt = _db_count_samples()
    if not rows:
        return {"count": cnt, "last_id": None, "last_ts": None}
    r = rows[0]
    return {"count": cnt, "last_id": r.get("id"), "last_ts": r.get("ts")}


@app.post("/settings/stage")
async def settings_stage(key: str = Form(""), value: str = Form("")):
    key = (key or "").strip()
    value = (value or "").strip()
    if not key:
        return RedirectResponse(url="/settings?status=error&msg=Missing+key", status_code=303)
    serial = _env("EG4_SERIAL_NUMBER")
    cur = _latest_settings_dict(serial)
    old = cur.get(key)
    staged = getattr(app.state, "staged", [])
    # Replace existing staged for same key
    staged = [s for s in staged if s.get("key") != key]
    staged.append({"key": key, "old": old, "new": value})
    app.state.staged = staged
    return RedirectResponse(url="/settings?status=ok&msg=Staged+1+change", status_code=303)


@app.post("/settings/clear")
async def settings_clear():
    app.state.staged = []
    return RedirectResponse(url="/settings?status=ok&msg=Cleared+staged", status_code=303)


@app.post("/settings/refresh")
async def settings_refresh():
    api = await _get_api(timeout=120)
    if not api:
        return RedirectResponse(url="/setup", status_code=303)
    try:
        params = await api.read_settings_async()
        pdict = getattr(params, "to_dict", lambda: {})()
        pdict = {k: v for k, v in pdict.items() if k not in {"success"}}
        _db_insert_settings(pdict, serial=getattr(api.get_selected_inverter(), "serialNum", None))
        return RedirectResponse(url="/settings?status=ok&msg=Baseline+refreshed", status_code=303)
    finally:
        await api.close()


@app.post("/settings/save-json")
async def settings_save_json():
    staged = getattr(app.state, "staged", [])
    if not staged:
        return RedirectResponse(url="/settings?status=warn&msg=Nothing+to+save", status_code=303)
    serial = _env("EG4_SERIAL_NUMBER")
    last_ts = _db_latest_settings_ts(serial=serial)
    data = {
        "serial": serial,
        "baseline_ts": last_ts.isoformat() + "Z" if last_ts else None,
        "created_ts": dt.datetime.utcnow().isoformat() + "Z",
        "changes": staged,
    }
    # write to ./data
    data_dir = os.path.abspath(os.path.join(os.getcwd(), "data"))
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, "staged_edits.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2))
    return RedirectResponse(url="/settings?status=ok&msg=Saved+staged+to+data/staged_edits.json", status_code=303)


@app.post("/settings/apply-batch")
async def settings_apply_batch(request: Request):
    staged = list(getattr(app.state, "staged", []) or [])
    if not staged:
        return RedirectResponse(url="/settings?status=warn&msg=No+staged+changes", status_code=303)
    api = await _get_api(timeout=90)
    if not api:
        return RedirectResponse(url="/setup", status_code=303)
    lock = getattr(app.state, "settings_lock", None)
    results: List[Dict[str, Any]] = []
    try:
        if lock is not None:
            await lock.acquire()
        for item in staged:
            key = item.get("key")
            new = item.get("new")
            ok = False
            verified = False
            err = None
            try:
                ok = await api.write_setting_async(key, new)
                if ok:
                    params2 = await api.read_settings_async()
                    pdict2 = getattr(params2, "to_dict", lambda: {})()
                    pdict2 = {k: v for k, v in pdict2.items() if k not in {"success"}}
                    _db_insert_settings(pdict2, serial=getattr(api.get_selected_inverter(), "serialNum", None))
                    if key in pdict2 and str(pdict2[key]) == str(new):
                        verified = True
            except Exception as e:
                err = str(e)
            results.append({"key": key, "new": new, "ok": ok, "verified": verified, "error": err})
        # Keep failures staged
        failures = [r for r in results if not (r.get("ok") and r.get("verified"))]
        app.state.staged = [{"key": r.get("key"), "old": None, "new": r.get("new")} for r in failures]
    finally:
        if lock is not None and lock.locked():
            lock.release()
        try:
            await api.close()
        except Exception:
            pass
    ok_count = sum(1 for r in results if r.get("ok") and r.get("verified"))
    fail_count = len(results) - ok_count
    msg = f"Applied+{len(results)}:+{ok_count}+ok,+{fail_count}+fail"
    return RedirectResponse(url=f"/settings?status=ok&msg={msg}", status_code=303)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("inverter_web.app:app", host="0.0.0.0", port=8000, reload=True)
