"""Automated tests for GridGuard Cloud API, external startup pre-seeding, EXAI Shapley, and perturbations."""

from __future__ import annotations

import os
import tempfile

from fastapi.testclient import TestClient

# Isolate test DB before importing app
_tmp_dir = tempfile.mkdtemp()
os.environ["GRIDGUARD_DB_PATH"] = os.path.join(_tmp_dir, "test_gridguard.db")

from app import app, store  # noqa: E402


def setup_function() -> None:
    store.clear_all()
    store.set_active_appliance("auto")


def test_startup_preseeds_external_kettle_and_charger() -> None:
    with TestClient(app) as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        dash = client.get("/api/dashboard").json()
        assert dash["counts"]["kettle_valid"] >= 15
        assert dash["counts"]["charger_valid"] >= 15


def test_auto_detect_charger_and_kettle() -> None:
    client = TestClient(app)
    r_chg = client.post(
        "/api/ingest",
        json={
            "device_id": "esp32-auto",
            "seq": 1,
            "uptime_ms": 2000,
            "ok": True,
            "voltage": 250.0,
            "current": 0.34,
            "power": 43.0,
            "energy": 0.01,
            "frequency": 50.0,
            "pf": 0.50,
        },
    )
    assert r_chg.status_code == 200
    assert r_chg.json()["appliance"] == "charger"
    assert len(r_chg.json()["xai_attributions"]) == 3

    r_idle = client.post(
        "/api/ingest",
        json={
            "device_id": "esp32-auto",
            "seq": 2,
            "uptime_ms": 4000,
            "ok": True,
            "voltage": 250.0,
            "current": 0.01,
            "power": 1.2,
            "energy": 0.01,
            "frequency": 50.0,
            "pf": 0.20,
        },
    )
    assert r_idle.status_code == 200
    assert r_idle.json()["appliance"] == "charger"

    r_ket = client.post(
        "/api/ingest",
        json={
            "device_id": "esp32-auto",
            "seq": 3,
            "uptime_ms": 6000,
            "ok": True,
            "voltage": 230.0,
            "current": 6.52,
            "power": 1500.0,
            "energy": 0.05,
            "frequency": 50.0,
            "pf": 0.99,
        },
    )
    assert r_ket.status_code == 200
    assert r_ket.json()["appliance"] == "kettle"


def test_ingest_kettle_and_event_detection() -> None:
    client = TestClient(app)
    store.set_active_appliance("kettle")
    for idx, (v, p) in enumerate(
        [(215.0, 1310.0), (222.0, 1398.0), (230.0, 1500.0), (238.0, 1606.0), (245.0, 1702.0)],
        start=1,
    ):
        r = client.post(
            "/api/ingest",
            json={
                "device_id": "esp32-test",
                "seq": idx,
                "uptime_ms": idx * 2000,
                "ok": True,
                "voltage": v,
                "current": round(p / v, 3),
                "power": p,
                "energy": 0.01 * idx,
                "frequency": 50.0,
                "pf": 0.99,
            },
        )
        assert r.status_code == 200
        assert r.json()["appliance"] == "kettle"

    r_gap = client.post(
        "/api/ingest",
        json={
            "device_id": "esp32-test",
            "seq": 8,
            "uptime_ms": 16000,
            "ok": True,
            "voltage": 230.0,
            "current": 6.52,
            "power": 1500.0,
            "energy": 0.06,
            "frequency": 50.0,
            "pf": 0.99,
        },
    )
    assert r_gap.status_code == 200

    r_err = client.post(
        "/api/ingest",
        json={
            "device_id": "esp32-test",
            "seq": 1,
            "uptime_ms": 2000,
            "ok": False,
            "event": "pzem_read_error",
        },
    )
    assert r_err.status_code == 200
    assert r_err.json()["rule_id"] == "XAI_NODE_READ_ERROR"

    dash = client.get("/api/dashboard").json()
    event_types = {e["event_type"] for e in dash["events"]}
    assert "packet_loss" in event_types
    assert "node_power_loss" in event_types
    assert "pzem_read_error" in event_types


def test_simulate_perturbations_and_exai_anomalies() -> None:
    with TestClient(app) as client:
        pert = client.get("/api/perturbations")
        assert pert.status_code == 200
        data = pert.json()
        assert data["data_source"]["kettle"] == "recorded"
        assert data["data_source"]["charger"] == "recorded"
        assert len(data["cases"]) == 5
        for case in data["cases"]:
            assert case["rule_consistent"] is True, f"Failed EXAI consistency on {case}"

        # Voltage swell (253V) should be explained & NOT flagged as an anomaly
        swell = client.post("/api/inject_fault", json={"fault_type": "voltage_swell_normal"})
        assert swell.status_code == 200
        assert swell.json()["rule_id"] == "XAI_VOLTAGE_COUNTERFACTUAL_NORMAL"
        assert swell.json()["ml_anomaly"] is False

        # +15% power surge should trigger EXAI power surge
        surge = client.post("/api/inject_fault", json={"fault_type": "power_surge_15"})
        assert surge.status_code == 200
        assert surge.json()["rule_id"] == "XAI_ANOMALY_POWER_SURGE"
        assert surge.json()["ml_anomaly"] is True

        # -15% power drop should trigger EXAI power drop
        drop = client.post("/api/inject_fault", json={"fault_type": "power_drop_15"})
        assert drop.status_code == 200
        assert drop.json()["rule_id"] == "XAI_ANOMALY_POWER_DROP"
        assert drop.json()["ml_anomaly"] is True

        # +5W charger idle baseline should trigger EXAI charger idle anomaly
        idle = client.post("/api/inject_fault", json={"fault_type": "charger_idle_5w"})
        assert idle.status_code == 200
        assert idle.json()["rule_id"] == "XAI_ANOMALY_CHARGER_IDLE"

        # PF degradation should trigger EXAI PF/Reactive Shapley driver
        pf_fault = client.post("/api/inject_fault", json={"fault_type": "pf_degradation"})
        assert pf_fault.status_code == 200
        assert pf_fault.json()["ml_anomaly"] is True
        assert pf_fault.json()["rule_id"] == "XAI_ANOMALY_PF_REACTIVE"
        assert len(pf_fault.json()["xai_attributions"]) == 3

        csv_res = client.get("/api/export.csv")
        assert csv_res.status_code == 200
        assert "corrected_power" in csv_res.text
