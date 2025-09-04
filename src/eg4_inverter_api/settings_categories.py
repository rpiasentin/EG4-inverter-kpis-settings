"""Settings categorization utilities.

Provides a token-based categorizer for inverter settings keys and an
Essentials group tailored for quick access.
"""

from typing import Dict, List, Tuple, DefaultDict
from collections import defaultdict


# Explicit essentials keys (case-sensitive as they appear in settings)
ESSENTIALS_KEYS: List[str] = [
    "HOLD_FLOATING_VOLTAGE",           # Float voltage
    "HOLD_SYSTEM_CHARGE_VOLT_LIMIT",   # Absorption/Charge voltage (confirm mapping)
    "HOLD_START_PV_VOLT",              # PV start voltage
]


# Category token map. Keys are category names, values are tokens to match
# within an uppercase parameter key. Order matters for priority (first match wins).
CATEGORY_TOKENS: List[Tuple[str, Tuple[str, ...]]] = [
    (
        "Battery & Charge",
        (
            "BAT", "CHG", "CHARGE", "DISCHG", "FLOAT", "ABSORB", "BULK",
            "EQUALIZATION", "SOC", "VBAT", "CAPACITY", "LEAD_ACID",
        ),
    ),
    (
        "PV & MPPT",
        (
            "PV_", "MPPT", "PVSTART", "START_PV", "PV_VOLT", "PV_CURRENT",
        ),
    ),
    (
        "Grid & Interconnect",
        (
            "GRID", "UTILITY", "AC_INPUT", "VOLT_WATT", "RECONNECT",
            "ANTI_ISLAND", "SELL_TO_GRID", "LVRT", "PF_CMD", "REACTIVE_POWER",
        ),
    ),
    (
        "Inverter Output & EPS",
        (
            "EPS", "OUTPUT", "AC_OUT", "FREQ_SET", "VOLT_SET",
        ),
    ),
    (
        "Schedules & Windows",
        (
            "HOUR", "MINUTE", "SCHEDULE", "TIME_", "DARK_START", "FORCED_CHARGE",
            "FORCED_DISCHARGE", "GEN_START", "GEN_END", "DIS_CHG_POWER_TIME",
        ),
    ),
    (
        "Smart Load & Shedding",
        (
            "SMART_LOAD", "SHEDDING", "PEAK_SHAVING", "SPEC_LOAD_COMPENSATE",
        ),
    ),
    (
        "Generator",
        (
            "GEN_", "GENERATOR", "MAX_GEN_CHG", "GEN_CTRL",
        ),
    ),
    (
        "Protections & Limits",
        (
            "PROTECTION", "LIMIT", "UVF", "OVF", "DROOP", "HYSTERESIS", "BUS1",
            "QV_CURVE", "VOLT_LIMIT", "FREQ_LIMIT",
        ),
    ),
    (
        "Fan & Thermal",
        (
            "FAN", "TEMPR", "TEMP", "COOL", "COOL_DOWN",
        ),
    ),
    (
        "CT & Metering",
        (
            "CT_", "WATT_NODE", "METER", "SAMPLE_RATIO", "PVCT", "OUT_CT",
        ),
    ),
    (
        "System Config & Model",
        (
            "MODEL_", "DEVICE_TYPE", "MACHINE", "LCD", "LANGUAGE", "SET_MASTER",
            "COMPOSED_PHASE", "SERIAL_NUM", "WORKING_MODE",
        ),
    ),
    (
        "Feature Toggles",
        (
            "FUNC_", "FEATURE_",
        ),
    ),
    (
        "Model-Specific",
        (
            "_12K_",
        ),
    ),
]


def categorize_settings(settings: Dict[str, object]) -> Dict[str, List[Tuple[str, object]]]:
    """Group settings into categories based on token matches.

    Returns a dict of category -> list of (key, value), sorted by key.
    Keys that do not match any category are placed under "Uncategorized".
    """
    buckets: DefaultDict[str, List[Tuple[str, object]]] = defaultdict(list)
    for key, value in settings.items():
        u = key.upper()
        placed = False
        for category, tokens in CATEGORY_TOKENS:
            if any(t in u for t in tokens):
                buckets[category].append((key, value))
                placed = True
                break
        if not placed:
            buckets["Uncategorized"].append((key, value))

    # Sort each bucket by key for stable rendering
    return {cat: sorted(items, key=lambda kv: kv[0]) for cat, items in buckets.items()}


def get_essentials(settings: Dict[str, object]) -> List[Tuple[str, object]]:
    """Return essentials as a list of (key, value) when present in settings.

    Order follows ESSENTIALS_KEYS.
    """
    out: List[Tuple[str, object]] = []
    for k in ESSENTIALS_KEYS:
        if k in settings:
            out.append((k, settings[k]))
    return out

