"""GridGuard Cloud API: Wi-Fi telemetry ingest, voltage correction, ML anomaly layer, and dashboard."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
from typing import Any, Iterator

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from analysis import (
    apply_voltage_correction,
    build_synthetic_baseline_runs,
    detect_appliance,
    evaluate_perturbations,
    explain_with_exai,
    fit_ml_bundle,
    fit_voltage_model,
    run_ml_layer,
)
from seed_loader import load_external_seed_data
from storage import GridGuardStore

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
API_KEY = os.environ.get("GRIDGUARD_API_KEY", "").strip()

store = GridGuardStore()


def seed_baseline_if_needed(force: bool = False) -> dict[str, Any]:
    """Pre-seed DB on startup with normal kettle & charger data from Raghuna/Plugload-dataset."""
    kettle_valid = store.fetch_valid_readings(appliance="kettle", limit=50)
    charger_valid = store.fetch_valid_readings(appliance="charger", limit=50)

    # Clear legacy mislabeled kettle rows (<100W) if any exist from pre-autodetect runs
    has_polluted_kettle = any((r.get("power") or 0.0) < 100.0 and (r.get("power") or 0.0) > 4.5 for r in kettle_valid)
    if has_polluted_kettle and not force:
        store.clear_all()
        kettle_valid = []
        charger_valid = []

    if not force and len(kettle_valid) >= 15 and len(charger_valid) >= 15:
        return {"seeded": 0, "source": "existing_db"}

    rows, source = load_external_seed_data()
    if not rows:
        synth = build_synthetic_baseline_runs()
        rows = synth["kettle"] + synth["charger"]
        source = "synthetic_fallback"

    inserted = _batch_insert_normal_seed(rows, device_id=f"seed:{source}")
    return {"seeded": inserted, "source": source}


def _batch_insert_normal_seed(rows: list[dict[str, Any]], device_id: str) -> int:
    by_app: dict[str, list[dict[str, Any]]] = {"kettle": [], "charger": []}
    for r in rows:
        app_name = str(r.get("appliance", ""))
        if app_name in by_app:
            by_app[app_name].append(r)

    inserted = 0
    seq = 1
    uptime = 1000
    for app_name, app_rows in by_app.items():
        if not app_rows:
            continue
        model = fit_voltage_model(app_rows, app_name)
        enriched: list[dict[str, Any]] = []
        for idx, r in enumerate(app_rows):
            v = float(r["voltage"])
            p = float(r["power"])
            c = float(r["current"])
            pf_val = float(r["pf"])
            corr_p, _, raw_res, corr_res = apply_voltage_correction(v, p, model)
            enriched.append(
                {
                    "device_id": device_id,
                    "appliance": app_name,
                    "seq": seq + idx,
                    "uptime_ms": uptime + idx * 2000,
                    "ok": True,
                    "voltage": v,
                    "current": c,
                    "power": p,
                    "energy": round((inserted + idx) * 0.002, 3),
                    "frequency": 50.0,
                    "pf": pf_val,
                    "corrected_power": corr_p,
                    "raw_residual": raw_res,
                    "residual": corr_res,
                }
            )
        bundle = fit_ml_bundle(enriched, app_name)
        for idx, item in enumerate(enriched):
            ml_label, ml_score, ml_anom = run_ml_layer(
                item, enriched, model, item["corrected_power"], bundle=bundle
            )
            xai_tag, explanation, attrs, _ = explain_with_exai(
                item,
                model,
                item["corrected_power"],
                ml_label,
                ml_score,
                ml_anom,
                bundle=bundle,
                active_run_length=idx + 1,
                nominal_run_length=len(enriched) + 10,
            )
            store.insert_reading(
                {
                    **item,
                    "ml_label": ml_label,
                    "ml_score": ml_score,
                    "ml_anomaly": ml_anom,
                    "explanation": explanation,
                    "rule_id": xai_tag,
                    "xai_attributions": attrs,
                }
            )
            inserted += 1
        seq += len(app_rows)
        uptime += len(app_rows) * 2000
    return inserted


@asynccontextmanager
async def lifespan(_app: FastAPI) -> Iterator[None]:
    seed_baseline_if_needed(force=False)
    yield


app = FastAPI(
    title="GridGuard Cloud",
    description="Wi-Fi ESP32 + PZEM-004T cloud analytics, EXAI anomaly layer, and Chart.js dashboard",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class TelemetryIn(BaseModel):
    device_id: str = Field(default="gridguard-node-1", max_length=64)
    appliance: str | None = Field(default=None)
    seq: int | None = Field(default=None, ge=0)
    uptime_ms: int | None = Field(default=None, ge=0)
    ok: bool = True
    event: str | None = None
    voltage: float | None = None
    current: float | None = None
    power: float | None = None
    energy: float | None = None
    frequency: float | None = None
    pf: float | None = None


class ApplianceSwitch(BaseModel):
    appliance: str


class FaultInjectRequest(BaseModel):
    fault_type: str


ALERT_RULE_IDS = {
    "XAI_ANOMALY_POWER_SURGE",
    "XAI_ANOMALY_POWER_DROP",
    "XAI_ANOMALY_PF_REACTIVE",
    "XAI_ANOMALY_MULTIVARIATE",
    "XAI_ANOMALY_DURATION_DRIFT",
    "XAI_ANOMALY_CHARGER_IDLE",
    "XAI_NODE_READ_ERROR",
}

VOLTAGE_EXPLAINED_RULES = {
    "XAI_VOLTAGE_COUNTERFACTUAL_NORMAL",
}


def _verify_api_key(x_api_key: str | None) -> None:
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


def _compute_active_run_length(
    history: list[dict[str, Any]],
    appliance: str,
    device_id: str,
    current_power: float,
) -> int:
    if current_power < 4.5:
        return 0
    count = 1
    for r in reversed(history):
        dev = str(r.get("device_id") or "")
        if dev.startswith("seed:") or dev != device_id:
            continue
        if r.get("appliance") != appliance or not r.get("ok", 1):
            continue
        if float(r.get("power") or 0.0) >= 4.5:
            count += 1
        else:
            break
    return count


def _process_and_store(payload: TelemetryIn) -> dict[str, Any]:
    configured = (payload.appliance or store.get_active_appliance()).strip().lower()
    if configured not in {"auto", "kettle", "charger"}:
        configured = store.get_active_appliance()

    # Check sequence gaps (packet loss) and uptime drops (node power loss / reboot)
    prev = store.get_last_device_reading(payload.device_id)
    if prev is not None:
        if (
            payload.uptime_ms is not None
            and prev.get("uptime_ms") is not None
            and payload.uptime_ms < int(prev["uptime_ms"])
        ):
            store.insert_event(
                payload.device_id,
                "node_power_loss",
                f"Node rebooted (uptime_ms {prev['uptime_ms']} -> {payload.uptime_ms})",
            )
        elif (
            payload.seq is not None
            and prev.get("seq") is not None
            and payload.seq > int(prev["seq"]) + 1
        ):
            missed = payload.seq - int(prev["seq"]) - 1
            store.insert_event(
                payload.device_id,
                "packet_loss",
                f"Missed {missed} packet(s) (seq {prev['seq']} -> {payload.seq})",
            )

    if not payload.ok:
        err_app = (
            store.get_last_detected_appliance()
            if configured == "auto"
            else configured
        )
        event_name = payload.event or "pzem_read_error"
        store.insert_event(payload.device_id, event_name, "ESP32 reported failed PZEM read (NaN)")
        xai_tag, explanation, attrs, _ = explain_with_exai(
            {"ok": False},
            fit_voltage_model([], err_app),
            0.0,
            "error",
            1.0,
            True,
        )
        record = {
            "device_id": payload.device_id,
            "appliance": err_app,
            "seq": payload.seq,
            "uptime_ms": payload.uptime_ms,
            "ok": False,
            "ml_label": "error",
            "ml_score": 1.0,
            "ml_anomaly": True,
            "explanation": explanation,
            "rule_id": xai_tag,
            "xai_attributions": attrs,
        }
        row_id = store.insert_reading(record)
        return {"id": row_id, **record}

    history_all = store.fetch_valid_readings(limit=500)
    v = float(payload.voltage or 0.0)
    p = float(payload.power or 0.0)
    c = float(payload.current or 0.0)
    pf_val = float(payload.pf or 0.0)

    if configured in {"kettle", "charger"}:
        appliance = configured
    else:
        appliance, _ = detect_appliance(
            {"power": p, "current": c, "pf": pf_val},
            history_all,
            fallback_appliance=store.get_last_detected_appliance(),
        )

    history_app = [r for r in history_all if r.get("appliance") == appliance]
    model = fit_voltage_model(history_app, appliance)
    corr_p, expected_p, raw_res, corr_res = apply_voltage_correction(v, p, model)

    reading_dict = {
        "device_id": payload.device_id,
        "appliance": appliance,
        "seq": payload.seq,
        "uptime_ms": payload.uptime_ms,
        "ok": True,
        "voltage": v,
        "current": c,
        "power": p,
        "energy": float(payload.energy or 0.0),
        "frequency": float(payload.frequency or 0.0),
        "pf": pf_val,
    }

    ml_bundle = fit_ml_bundle(history_all, appliance)
    ml_label, ml_score, ml_anomaly = run_ml_layer(
        reading_dict, history_all, model, corr_p, bundle=ml_bundle
    )
    run_len = _compute_active_run_length(history_app, appliance, payload.device_id, p)
    xai_tag, explanation, attrs, _ = explain_with_exai(
        reading_dict,
        model,
        corr_p,
        ml_label,
        ml_score,
        ml_anomaly,
        bundle=ml_bundle,
        active_run_length=run_len,
    )

    record = {
        **reading_dict,
        "corrected_power": corr_p,
        "expected_power": expected_p,
        "raw_residual": raw_res,
        "residual": corr_res,
        "ml_label": ml_label,
        "ml_score": ml_score,
        "ml_anomaly": ml_anomaly,
        "explanation": explanation,
        "rule_id": xai_tag,
        "xai_attributions": attrs,
    }
    row_id = store.insert_reading(record)
    return {
        "id": row_id,
        **record,
        "voltage_model": {
            "p0": model.p0,
            "k": model.k,
            "v_ref": model.v_ref,
            "fitted": model.fitted,
        },
    }


@app.get("/", response_class=FileResponse)
def index() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/ingest")
def ingest(
    payload: TelemetryIn,
    x_api_key: str | None = Header(default=None),
) -> dict[str, Any]:
    _verify_api_key(x_api_key)
    return _process_and_store(payload)


@app.post("/api/appliance")
def switch_appliance(body: ApplianceSwitch) -> dict[str, str]:
    try:
        active = store.set_active_appliance(body.appliance)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"active_appliance": active}


@app.get("/api/dashboard")
def dashboard(limit: int = 80, appliance: str | None = None) -> dict[str, Any]:
    active_mode = store.get_active_appliance()
    readings = store.fetch_recent_readings(limit=min(max(limit, 10), 500))
    latest = readings[-1] if readings else None

    detected_appliance = (
        str(latest["appliance"])
        if latest and latest.get("appliance") in {"kettle", "charger"}
        else store.get_last_detected_appliance()
    )
    target_app = (
        appliance
        if appliance in {"kettle", "charger"}
        else (detected_appliance if active_mode == "auto" else active_mode)
    )

    app_valid = store.fetch_valid_readings(appliance=target_app, limit=500)
    kettle_valid = store.fetch_valid_readings(appliance="kettle", limit=500)
    charger_valid = store.fetch_valid_readings(appliance="charger", limit=500)

    k_model = fit_voltage_model(kettle_valid, "kettle")
    c_model = fit_voltage_model(charger_valid, "charger")
    events = store.fetch_recent_events(limit=25)

    annotated_readings: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []
    suppressed_count = 0
    for r in readings:
        is_anom = bool(r.get("ml_anomaly")) or (r.get("rule_id") in ALERT_RULE_IDS)
        item = {**r, "is_anomaly": is_anom}
        annotated_readings.append(item)
        if is_anom:
            anomalies.append(item)
        if r.get("rule_id") in VOLTAGE_EXPLAINED_RULES:
            suppressed_count += 1

    latest_annotated = annotated_readings[-1] if annotated_readings else None

    return {
        "active_appliance": active_mode,
        "detected_appliance": detected_appliance,
        "target_appliance": target_app,
        "latest": latest_annotated,
        "readings": annotated_readings,
        "anomalies": list(reversed(anomalies[-20:])),
        "events": events,
        "counts": {
            "total_readings": len(readings),
            "kettle_valid": len(kettle_valid),
            "charger_valid": len(charger_valid),
            "target_valid": len(app_valid),
            "anomalies": len(anomalies),
            "suppressed_voltage_swings": suppressed_count,
            "events": len(events),
        },
        "models": {
            "kettle": {
                "p0": k_model.p0,
                "k": k_model.k,
                "v_ref": k_model.v_ref,
                "fitted": k_model.fitted,
                "samples": k_model.sample_count,
            },
            "charger": {
                "p0": c_model.p0,
                "k": c_model.k,
                "v_ref": c_model.v_ref,
                "fitted": c_model.fitted,
                "samples": c_model.sample_count,
            },
        },
    }


@app.get("/api/perturbations")
def perturbations() -> dict[str, Any]:
    kettle_valid = store.fetch_valid_readings(appliance="kettle", limit=200)
    charger_valid = store.fetch_valid_readings(appliance="charger", limit=200)
    return evaluate_perturbations(kettle_valid, charger_valid)


@app.post("/api/simulate")
def simulate_demo_data() -> dict[str, Any]:
    """Seed normal kettle and charger baseline runs from Raghuna/Plugload-dataset."""
    return seed_baseline_if_needed(force=True)


@app.post("/api/inject_fault")
def inject_fault(body: FaultInjectRequest) -> dict[str, Any]:
    """Inject a safe live test case through the real cloud ML + rule pipeline for demoing."""
    active_mode = store.get_active_appliance()
    target_app = (
        store.get_last_detected_appliance()
        if active_mode == "auto"
        else active_mode
    )
    kettle_valid = store.fetch_valid_readings(appliance="kettle", limit=200)
    charger_valid = store.fetch_valid_readings(appliance="charger", limit=200)
    k_model = fit_voltage_model(kettle_valid, "kettle")
    c_model = fit_voltage_model(charger_valid, "charger")
    model = k_model if target_app == "kettle" else c_model

    ft = body.fault_type.strip().lower()
    prev = store.get_last_device_reading("gridguard-demo-fault")
    next_seq = (int(prev["seq"]) + 1) if prev and prev.get("seq") is not None else 1
    next_uptime = (int(prev["uptime_ms"]) + 2000) if prev and prev.get("uptime_ms") is not None else 2000

    if ft == "voltage_swell_normal":
        v = 253.0
        p = round(k_model.p0 * ((v / k_model.v_ref) ** k_model.k), 2)
        payload = TelemetryIn(
            device_id="gridguard-demo-fault",
            appliance="kettle",
            seq=next_seq,
            uptime_ms=next_uptime,
            ok=True,
            voltage=v,
            current=round(p / v, 3),
            power=p,
            energy=0.05,
            frequency=50.0,
            pf=0.99,
        )
    elif ft == "power_surge_15":
        v = 230.0
        p = round(model.p0 * 1.15, 2)
        pf = 0.99 if target_app == "kettle" else 0.58
        payload = TelemetryIn(
            device_id="gridguard-demo-fault",
            appliance=target_app,
            seq=next_seq,
            uptime_ms=next_uptime,
            ok=True,
            voltage=v,
            current=round(p / (v * pf), 3),
            power=p,
            energy=0.05,
            frequency=50.0,
            pf=pf,
        )
    elif ft == "power_drop_15":
        v = 230.0
        p = round(model.p0 * 0.85, 2)
        pf = 0.98 if target_app == "kettle" else 0.55
        payload = TelemetryIn(
            device_id="gridguard-demo-fault",
            appliance=target_app,
            seq=next_seq,
            uptime_ms=next_uptime,
            ok=True,
            voltage=v,
            current=round(p / (v * pf), 3),
            power=p,
            energy=0.05,
            frequency=50.0,
            pf=pf,
        )
    elif ft == "pf_degradation":
        v = 230.0
        p = round(model.p0, 2)
        pf = 0.22 if target_app == "kettle" else 0.08
        payload = TelemetryIn(
            device_id="gridguard-demo-fault",
            appliance=target_app,
            seq=next_seq,
            uptime_ms=next_uptime,
            ok=True,
            voltage=v,
            current=round(p / (v * pf), 3),
            power=p,
            energy=0.05,
            frequency=50.0,
            pf=pf,
        )
    elif ft == "charger_idle_5w":
        v = 230.0
        p = 6.8
        pf = 0.25
        payload = TelemetryIn(
            device_id="gridguard-demo-fault",
            appliance="charger",
            seq=next_seq,
            uptime_ms=next_uptime,
            ok=True,
            voltage=v,
            current=round(p / (v * pf), 3),
            power=p,
            energy=0.05,
            frequency=50.0,
            pf=pf,
        )
    else:
        raise HTTPException(status_code=400, detail=f"Unknown fault_type: {body.fault_type}")

    return _process_and_store(payload)


@app.post("/api/clear")
def clear_data() -> dict[str, str]:
    store.clear_all()
    return {"status": "cleared"}


@app.get("/api/export.csv")
def export_csv() -> Response:
    csv_text = store.export_csv()
    return PlainTextResponse(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=gridguard_telemetry.csv"},
    )
