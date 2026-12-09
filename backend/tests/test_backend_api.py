"""Comprehensive API, Alembic migration, deduplication, auth, and ML inference tests."""

from __future__ import annotations

from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.core.rate_limit import rate_limiter  # noqa: E402
from backend.app.main import create_app  # noqa: E402
from backend.app.models.database import configure_database, get_engine  # noqa: E402
from backend.app.services.inference_service import reset_inference_engine_cache  # noqa: E402


@pytest.fixture()
def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_backend.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("GRIDGUARD_API_KEY", "")
    monkeypatch.setenv("REQUIRE_API_KEY", "false")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")

    get_settings.cache_clear()
    reset_inference_engine_cache()
    rate_limiter.reset()

    alembic_cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")

    configure_database(db_url)
    app = create_app()
    with TestClient(app) as client:
        yield client


def test_alembic_creates_all_six_tables(api_client: TestClient) -> None:
    inspector = inspect(get_engine())
    tables = set(inspector.get_table_names())
    expected = {
        "devices",
        "sensor_readings",
        "anomaly_events",
        "model_versions",
        "inference_results",
        "device_status",
    }
    assert expected.issubset(tables)

    health = api_client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["database"] == "connected"


def test_batch_ingest_deduplication_and_background_inference(api_client: TestClient) -> None:
    batch_payload = {
        "device_id": "gridguard-node-1",
        "sent_uptime_ms": 10000,
        "buffered_dropped": 0,
        "readings": [
            {
                "seq": 1,
                "uptime_ms": 2000,
                "ok": True,
                "voltage": 246.5,
                "current": 0.122,
                "power": 20.1,
                "energy": 0.010,
                "frequency": 50.0,
                "pf": 0.67,
            },
            {
                "seq": 2,
                "uptime_ms": 4000,
                "ok": True,
                "voltage": 246.6,
                "current": 0.121,
                "power": 20.0,
                "energy": 0.010,
                "frequency": 50.0,
                "pf": 0.67,
            },
            {
                "seq": 3,
                "uptime_ms": 6000,
                "ok": True,
                "voltage": 262.0,
                "current": 0.300,
                "power": 65.0,
                "energy": 0.011,
                "frequency": 50.0,
                "pf": 0.83,
            },
            {
                "seq": 4,
                "uptime_ms": 8000,
                "ok": False,
                "event": "pzem_read_error",
            },
        ],
    }

    r1 = api_client.post("/api/v1/readings/batch", json=batch_payload)
    assert r1.status_code == 201
    body1 = r1.json()
    assert body1["accepted"] == 4
    assert body1["duplicates_ignored"] == 0
    assert body1["inference_scheduled"] is True

    # Retry identical batch: must be idempotent with 0 duplicates inserted.
    r2 = api_client.post("/api/v1/readings/batch", json=batch_payload)
    assert r2.status_code == 201
    body2 = r2.json()
    assert body2["accepted"] == 0
    assert body2["duplicates_ignored"] == 4

    history = api_client.get("/api/v1/readings/history?device_id=gridguard-node-1").json()
    assert len(history) == 4
    assert history[0]["timestamp"] < history[1]["timestamp"] < history[2]["timestamp"]
    assert history[3]["data_quality"] == "SENSOR_ERROR"

    latest = api_client.get("/api/v1/readings/latest?device_id=gridguard-node-1").json()
    assert latest["reading"]["seq"] == 4
    assert latest["inference"]["sensor_fault"] is True
    assert latest["inference"]["is_anomaly"] is False

    anomalies = api_client.get("/api/v1/anomalies?device_id=gridguard-node-1").json()
    categories = {a["event_category"] for a in anomalies}
    assert "over_voltage" in categories
    assert "sensor_communication_failure" in categories

    # Confirm human label on an anomaly without overwriting model prediction.
    over_v_event = next(a for a in anomalies if a["event_category"] == "over_voltage")
    assert "RULE_OVER_VOLTAGE" in over_v_event["triggered_rules"]
    assert over_v_event["supporting_reading"]["voltage"] == 262.0
    assert len(over_v_event["feature_contributions"]) >= 1
    labeled = api_client.post(
        f"/api/v1/anomalies/{over_v_event['id']}/label",
        json={"confirmed_label": "confirmed_grid_swell"},
    )
    assert labeled.status_code == 200
    assert labeled.json()["confirmed_label"] == "confirmed_grid_swell"

    summary = api_client.get("/api/v1/analytics/summary?device_id=gridguard-node-1").json()
    assert summary["total_readings"] == 4
    assert summary["valid_readings"] == 3
    assert summary["sensor_error_readings"] == 1
    assert summary["voltage"]["max"] == 262.0

    dev_status = api_client.get("/api/v1/devices/gridguard-node-1/status").json()
    assert dev_status["connectivity_status"] == "online"
    assert dev_status["sensor_status"] == "sensor_error"
    assert dev_status["last_seq"] == 4


def test_api_key_auth_ml_predict_and_rate_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "auth_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("GRIDGUARD_API_KEY", "super-secret-test-key")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "3")
    get_settings.cache_clear()
    reset_inference_engine_cache()
    rate_limiter.reset()

    alembic_cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")

    configure_database(db_url)
    with TestClient(create_app()) as client:
        unauth = client.post(
            "/api/v1/readings",
            json={"device_id": "node-auth", "voltage": 230.0, "current": 0.2, "power": 30.0},
        )
        assert unauth.status_code == 401

        headers = {"X-API-Key": "super-secret-test-key"}
        ok_res = client.post(
            "/api/v1/readings",
            headers=headers,
            json={
                "device_id": "node-auth",
                "seq": 1,
                "uptime_ms": 1000,
                "voltage": 230.0,
                "current": 0.2,
                "power": 30.0,
                "frequency": 50.0,
                "pf": 0.65,
            },
        )
        assert ok_res.status_code == 201

        pred = client.post(
            "/api/v1/ml/predict",
            headers=headers,
            json={"voltage": 180.0, "current": 0.5, "power": 80.0, "frequency": 50.0, "power_factor": 0.8},
        )
        assert pred.status_code == 200
        assert pred.json()["is_anomaly"] is True
        assert pred.json()["event_category"] == "under_voltage"

        ml_status = client.get("/api/v1/ml/status")
        assert ml_status.status_code == 200
        assert ml_status.json()["rule_detector"]["available"] is True

        # 3rd hit succeeded above (ingest + predict = 2); 3rd protected hit passes, 4th trips 429.
        third = client.post(
            "/api/v1/ml/predict",
            headers=headers,
            json={"voltage": 230.0, "current": 0.2, "power": 30.0, "frequency": 50.0, "power_factor": 0.7},
        )
        assert third.status_code == 200
        fourth = client.post(
            "/api/v1/ml/predict",
            headers=headers,
            json={"voltage": 230.0, "current": 0.2, "power": 30.0, "frequency": 50.0, "power_factor": 0.7},
        )
        assert fourth.status_code == 429


def test_security_hardening_reboot_dedup_and_out_of_range_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "hardening.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("GRIDGUARD_API_KEY", "")
    monkeypatch.setenv("REQUIRE_API_KEY", "true")
    monkeypatch.setenv("REQUIRE_API_KEY_FOR_READS", "true")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "2")
    get_settings.cache_clear()
    reset_inference_engine_cache()
    rate_limiter.reset()

    alembic_cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")
    configure_database(db_url)

    with TestClient(create_app()) as client:
        # REQUIRE_API_KEY=true with empty key fails closed (503).
        no_key_cfg = client.post(
            "/api/v1/readings",
            json={"device_id": "node-sec", "voltage": 230.0},
        )
        assert no_key_cfg.status_code == 503

    monkeypatch.setenv("GRIDGUARD_API_KEY", "hardening-secret-key")
    get_settings.cache_clear()
    rate_limiter.reset()

    with TestClient(create_app()) as client:
        # Protected reads require X-API-Key when REQUIRE_API_KEY_FOR_READS=true.
        assert client.get("/api/v1/devices").status_code == 401
        headers = {"X-API-Key": "hardening-secret-key"}
        assert client.get("/api/v1/devices", headers=headers).status_code == 200

        # Proxy header rate limiting isolates different X-Real-IP clients.
        for _ in range(2):
            r_ip1 = client.post(
                "/api/v1/ml/predict",
                headers={**headers, "X-Real-IP": "10.0.0.1"},
                json={"voltage": 230.0, "current": 0.1, "power": 15.0, "frequency": 50.0, "pf": 0.65},
            )
            assert r_ip1.status_code == 200
        assert (
            client.post(
                "/api/v1/ml/predict",
                headers={**headers, "X-Real-IP": "10.0.0.1"},
                json={"voltage": 230.0},
            ).status_code
            == 429
        )
        assert (
            client.post(
                "/api/v1/ml/predict",
                headers={**headers, "X-Real-IP": "10.0.0.2"},
                json={"voltage": 230.0},
            ).status_code
            == 200
        )

        # Single glitched out-of-range item in batch is stored as OUT_OF_RANGE (not HTTP 422).
        rate_limiter.reset()
        batch_oor = client.post(
            "/api/v1/readings/batch",
            headers=headers,
            json={
                "device_id": "node-reboot",
                "readings": [
                    {
                        "seq": 1,
                        "uptime_ms": 2000,
                        "timestamp": "2026-12-09T10:00:00Z",
                        "ok": True,
                        "voltage": 230.0,
                        "current": 0.2,
                        "power": 30.0,
                        "frequency": 50.0,
                        "pf": 0.65,
                    },
                    {
                        "seq": 2,
                        "uptime_ms": 4000,
                        "timestamp": "2026-12-09T10:00:02Z",
                        "ok": True,
                        "voltage": 650.0,
                        "current": 0.2,
                        "power": 30.0,
                        "frequency": 50.0,
                        "pf": 0.65,
                    },
                ],
            },
        )
        assert batch_oor.status_code == 201
        assert batch_oor.json()["accepted"] == 2

        # Post-reboot session (>5 min later) with same seq=1, uptime_ms=2000 must NOT collide.
        reboot_batch = client.post(
            "/api/v1/readings/batch",
            headers=headers,
            json={
                "device_id": "node-reboot",
                "readings": [
                    {
                        "seq": 1,
                        "uptime_ms": 2000,
                        "timestamp": "2026-12-09T10:20:00Z",
                        "ok": True,
                        "voltage": 231.0,
                        "current": 0.2,
                        "power": 31.0,
                        "frequency": 50.0,
                        "pf": 0.67,
                    }
                ],
            },
        )
        assert reboot_batch.status_code == 201
        assert reboot_batch.json()["accepted"] == 1

        history = client.get("/api/v1/readings/history?device_id=node-reboot", headers=headers).json()
        assert len(history) == 3
        assert any(r["data_quality"] == "OUT_OF_RANGE" for r in history)
        rate_limiter.reset()
        assert client.post("/api/v1/ml/reload", headers=headers).status_code == 200
        assert client.get("/api/v1/ml/predictions/recent?device_id=node-reboot", headers=headers).status_code == 200


def test_load_plug_in_plug_out_and_type_change_logged_as_incidents(api_client: TestClient) -> None:
    batch = {
        "device_id": "node-load-events",
        "sent_uptime_ms": 10000,
        "readings": [
            {"seq": 1, "uptime_ms": 2000, "ok": True, "voltage": 245.0, "current": 0.0, "power": 0.0, "frequency": 50.0, "pf": 0.0},
            {"seq": 2, "uptime_ms": 4000, "ok": True, "voltage": 245.0, "current": 0.233, "power": 36.5, "frequency": 50.0, "pf": 0.64},
            {"seq": 3, "uptime_ms": 6000, "ok": True, "voltage": 237.6, "current": 3.98, "power": 948.0, "frequency": 50.0, "pf": 1.0},
            {"seq": 4, "uptime_ms": 8000, "ok": True, "voltage": 246.0, "current": 0.0, "power": 0.0, "frequency": 50.0, "pf": 0.0},
        ],
    }
    res = api_client.post("/api/v1/readings/batch", json=batch)
    assert res.status_code == 201
    assert res.json()["accepted"] == 4

    anomalies = api_client.get("/api/v1/anomalies?device_id=node-load-events").json()
    cats = [a["event_category"] for a in anomalies]
    assert "appliance_unplugged" in cats
    assert "load_type_changed" in cats
    assert "appliance_plugged_in" in cats

    latest = api_client.get("/api/v1/readings/latest?device_id=node-load-events").json()
    assert latest["inference"]["is_anomaly"] is False
    assert latest["inference"]["event_category"] == "appliance_unplugged"
