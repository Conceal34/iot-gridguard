"""Fetch and cache normal Kettle & Laptop/Charger baseline readings from Raghuna/Plugload-dataset."""

from __future__ import annotations

import csv
import io
import os
import urllib.request
from typing import Any

PLUGLOAD_CSV_URL = (
    "https://raw.githubusercontent.com/Raghuna/Plugload-dataset/master/pldata.csv"
)

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
CACHED_SEED_CSV = os.path.join(DATA_DIR, "plugload_seed.csv")

# Representative normal appliances spanning 200V, 210V, 220V, 230V in pldata.csv
KETTLE_DEVICE_NAME = "k10 prestige 1500w"
CHARGER_DEVICE_NAME = "l6 Acer Aspire v5531"


def _extract_seed_rows(raw_csv_text: str) -> list[dict[str, Any]]:
    """Extract normal active kettle & laptop-charger rows across V200-V230."""
    reader = csv.DictReader(io.StringIO(raw_csv_text))
    kettle_bins: dict[str, list[dict[str, Any]]] = {}
    charger_bins: dict[str, list[dict[str, Any]]] = {}

    for row in reader:
        dev = (row.get("device") or "").strip()
        name = (row.get("device name") or "").strip()
        status = (row.get("Status") or "").strip().lower()
        vrange = (row.get("voltagerange") or "").strip()

        if status != "on":
            continue

        try:
            v = float(row["v"])
            i = float(row["i"])
            p = float(row["p"])
            pf = float(row["pf"])
        except (KeyError, TypeError, ValueError):
            continue

        if dev == "Ketlles" and name == KETTLE_DEVICE_NAME and p >= 500.0:
            kettle_bins.setdefault(vrange, []).append(
                {
                    "appliance": "kettle",
                    "source_device": name,
                    "voltagerange": vrange,
                    "voltage": round(v, 2),
                    "current": round(i, 3),
                    "power": round(p, 2),
                    "pf": round(pf, 3),
                }
            )
        elif dev == "Laptop" and name == CHARGER_DEVICE_NAME and 15.0 <= p <= 35.0:
            charger_bins.setdefault(vrange, []).append(
                {
                    "appliance": "charger",
                    "source_device": name,
                    "voltagerange": vrange,
                    "voltage": round(v, 2),
                    "current": round(i, 3),
                    "power": round(p, 2),
                    "pf": round(pf, 3),
                }
            )

    selected: list[dict[str, Any]] = []
    # Take up to 10 samples per voltage bin (V200, V210, V220, V230 -> ~40 per appliance)
    for vrange in sorted(kettle_bins):
        selected.extend(kettle_bins[vrange][:10])
    for vrange in sorted(charger_bins):
        selected.extend(charger_bins[vrange][:10])
    return selected


def _write_cache(rows: list[dict[str, Any]], path: str = CACHED_SEED_CSV) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fieldnames = ["appliance", "source_device", "voltagerange", "voltage", "current", "power", "pf"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _read_cache(path: str = CACHED_SEED_CSV) -> list[dict[str, Any]]:
    if not os.path.isfile(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    parsed: list[dict[str, Any]] = []
    for r in rows:
        parsed.append(
            {
                "appliance": r["appliance"],
                "source_device": r.get("source_device", ""),
                "voltagerange": r.get("voltagerange", ""),
                "voltage": float(r["voltage"]),
                "current": float(r["current"]),
                "power": float(r["power"]),
                "pf": float(r["pf"]),
            }
        )
    return parsed


def load_external_seed_data(force_remote: bool = False) -> tuple[list[dict[str, Any]], str]:
    """Load normal Kettle & Charger seed data from cached CSV or GitHub Raghuna/Plugload-dataset.

    Returns (rows, source_label).
    """
    if not force_remote and os.path.isfile(CACHED_SEED_CSV):
        cached = _read_cache(CACHED_SEED_CSV)
        if cached:
            return cached, "cached_plugload_dataset"

    try:
        with urllib.request.urlopen(PLUGLOAD_CSV_URL, timeout=15) as resp:
            raw_text = resp.read().decode("utf-8", errors="replace")
        extracted = _extract_seed_rows(raw_text)
        if extracted:
            _write_cache(extracted, CACHED_SEED_CSV)
            return extracted, "github_plugload_dataset"
    except Exception:
        pass

    cached = _read_cache(CACHED_SEED_CSV)
    if cached:
        return cached, "cached_plugload_dataset"
    return [], "unavailable"
