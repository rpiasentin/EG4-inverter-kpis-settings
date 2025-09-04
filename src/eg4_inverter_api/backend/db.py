import os
import json
import datetime as dt
from typing import Optional, Dict, Any, List

from sqlalchemy import (
    Column,
    Integer,
    DateTime,
    String,
    Text,
    create_engine,
    select,
    func,
    Index,
)
from sqlalchemy.orm import declarative_base, Session


Base = declarative_base()


def _default_db_path() -> str:
    # Prefer /data when running in container; fall back to repo ./data
    base = os.getenv("EG4_DB_DIR") or "/data"
    if not os.path.isdir(base):
        base = os.path.abspath(os.path.join(os.getcwd(), "data"))
        os.makedirs(base, exist_ok=True)
    return os.path.join(base, os.getenv("EG4_DB_FILENAME", "eg4.db"))


def get_db_url() -> str:
    db_path = os.getenv("EG4_DB_PATH", _default_db_path())
    return f"sqlite:///{db_path}"


class Sample(Base):
    __tablename__ = "samples"

    id = Column(Integer, primary_key=True)
    ts = Column(DateTime(timezone=False), nullable=False, index=True)
    serial = Column(String(64), nullable=True, index=True)
    runtime = Column(Text, nullable=True)  # JSON text
    energy = Column(Text, nullable=True)   # JSON text
    battery = Column(Text, nullable=True)  # JSON text


Index("idx_samples_serial_ts", Sample.serial, Sample.ts)


class SettingsHistory(Base):
    __tablename__ = "settings_history"

    id = Column(Integer, primary_key=True)
    ts = Column(DateTime(timezone=False), nullable=False, index=True)
    serial = Column(String(64), nullable=True, index=True)
    settings = Column(Text, nullable=False)  # JSON text of full settings dump

Index("idx_settings_serial_ts", SettingsHistory.serial, SettingsHistory.ts)

class AppConfig(Base):
    __tablename__ = "app_config"

    id = Column(Integer, primary_key=True)
    username = Column(String(256), nullable=True)
    password = Column(String(256), nullable=True)  # stored plaintext for dev; secure appropriately for prod
    base_url = Column(String(512), nullable=True)
    serial = Column(String(64), nullable=True)


def create_all() -> str:
    url = get_db_url()
    engine = create_engine(url, future=True)
    Base.metadata.create_all(engine)
    return url


def insert_sample(
    runtime: Optional[Dict[str, Any]] = None,
    energy: Optional[Dict[str, Any]] = None,
    battery: Optional[Dict[str, Any]] = None,
    serial: Optional[str] = None,
    ts: Optional[dt.datetime] = None,
) -> int:
    url = get_db_url()
    engine = create_engine(url, future=True)
    ts = ts or dt.datetime.utcnow()
    with Session(engine) as session:
        row = Sample(
            ts=ts,
            serial=serial,
            runtime=json.dumps(runtime or {}),
            energy=json.dumps(energy or {}),
            battery=json.dumps(battery or {}),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return row.id


def latest_settings_ts(serial: Optional[str] = None) -> Optional[dt.datetime]:
    """Return the most recent timestamp when full settings were saved.

    If a serial is provided, restrict to that inverter; otherwise consider all.
    Returns None when there is no saved settings history.
    """
    url = get_db_url()
    engine = create_engine(url, future=True)
    with Session(engine) as session:
        stmt = select(SettingsHistory.ts)
        if serial:
            stmt = stmt.where(SettingsHistory.serial == serial)
        stmt = stmt.order_by(SettingsHistory.ts.desc()).limit(1)
        row = session.execute(stmt).first()
        return row[0] if row else None


def latest_samples(limit: int = 10) -> List[Dict[str, Any]]:
    url = get_db_url()
    engine = create_engine(url, future=True)
    with Session(engine) as session:
        stmt = select(Sample).order_by(Sample.ts.desc()).limit(limit)
        rows = list(session.execute(stmt))
        out: List[Dict[str, Any]] = []
        for (row,) in rows:
            out.append(
                {
                    "id": row.id,
                    "ts": row.ts.isoformat(),
                    "serial": row.serial,
                    "runtime": row.runtime,
                    "energy": row.energy,
                    "battery": row.battery,
                }
            )
        return out


def count_samples() -> int:
    url = get_db_url()
    engine = create_engine(url, future=True)
    with Session(engine) as session:
        result = session.execute(select(func.count(Sample.id)))
        return int(result.scalar_one())


def insert_settings(settings: Dict[str, Any], serial: Optional[str] = None, ts: Optional[dt.datetime] = None) -> int:
    url = get_db_url()
    engine = create_engine(url, future=True)
    ts = ts or dt.datetime.utcnow()
    with Session(engine) as session:
        row = SettingsHistory(ts=ts, serial=serial, settings=json.dumps(settings or {}))
        session.add(row)
        session.commit()
        session.refresh(row)
        return row.id


def latest_settings(serial: Optional[str] = None) -> Dict[str, Any]:
    """Return the most recent settings JSON as a dict.

    If a serial is provided, restrict to that inverter; otherwise consider all.
    Returns an empty dict when there is no saved settings history or JSON parse fails.
    """
    url = get_db_url()
    engine = create_engine(url, future=True)
    with Session(engine) as session:
        stmt = select(SettingsHistory.settings)
        if serial:
            stmt = stmt.where(SettingsHistory.serial == serial)
        stmt = stmt.order_by(SettingsHistory.ts.desc()).limit(1)
        row = session.execute(stmt).first()
        if not row:
            return {}
        txt = row[0]
        try:
            data = json.loads(txt or "{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


# ----------------- APP CONFIG HELPERS -----------------

def _get_engine():
    return create_engine(get_db_url(), future=True)


def get_config() -> Dict[str, Optional[str]]:
    engine = _get_engine()
    with Session(engine) as session:
        row = session.get(AppConfig, 1)
        if not row:
            return {"username": None, "password": None, "base_url": None, "serial": None}
        return {
            "username": row.username,
            "password": row.password,
            "base_url": row.base_url,
            "serial": row.serial,
        }


def set_credentials(username: str, password: str, base_url: Optional[str] = None) -> None:
    engine = _get_engine()
    with Session(engine) as session:
        row = session.get(AppConfig, 1)
        if not row:
            row = AppConfig(id=1)
            session.add(row)
        row.username = username
        row.password = password
        row.base_url = base_url
        session.commit()


def set_serial(serial: Optional[str]) -> None:
    engine = _get_engine()
    with Session(engine) as session:
        row = session.get(AppConfig, 1)
        if not row:
            row = AppConfig(id=1)
            session.add(row)
        row.serial = serial
        session.commit()


def settings_history(serial: Optional[str] = None, limit: int = 2) -> List[Dict[str, Any]]:
    """Return recent settings snapshots (parsed) with timestamps.

    Each item: {"ts": iso8601 string, "serial": serial, "settings": dict}
    Newest first.
    """
    url = get_db_url()
    engine = create_engine(url, future=True)
    with Session(engine) as session:
        stmt = select(SettingsHistory).order_by(SettingsHistory.ts.desc()).limit(limit)
        if serial:
            stmt = select(SettingsHistory).where(SettingsHistory.serial == serial).order_by(SettingsHistory.ts.desc()).limit(limit)
        rows = list(session.execute(stmt))
        out: List[Dict[str, Any]] = []
        for (row,) in rows:
            try:
                settings = json.loads(row.settings or "{}")
                if not isinstance(settings, dict):
                    settings = {}
            except Exception:
                settings = {}
            out.append(
                {
                    "ts": row.ts.isoformat(),
                    "serial": row.serial,
                    "settings": settings,
                }
            )
        return out
