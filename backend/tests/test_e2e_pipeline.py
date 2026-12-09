"""Phase 8 end-to-end integration test covering serial/Wi-Fi payload -> API -> DB -> ML -> Analytics."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.core.rate_limit import rate_limiter  # noqa: E402
from backend.app.main import create_app  # noqa: E402
from backend.app.models.database import configure_database, session_scope  # noqa: E402
from backend.app.models.tables import DeviceStatus  # noqa: E402
from backend.app.services.inference_service import reset_inference_engine_cache  # noqa: E402
from gateway.app.parser import parse_serial_line  # noqa: E402
from gateway.app.validator import ReadingValidator  # noqa: E402
from ml.features.extractor import FeatureConfig, extract_rolling_features  # noqa: E402
from ml.preprocessing.cleaner import clean_telemetry_dataframe  # noqa: E402


def test_full_end_to_end_pipeline_and_device_offline_transition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "e2e.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("GRIDGUARD_API_KEY", "")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")
    monkeypatch.setenv("DEVICE_OFFLINE_THRESHOLD_SECONDS", "30")

    get_settings.cache_clear()
    reset_inference_engine_cache()
    rate_limiter.reset()

    alembic_cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")
    configure_database(db_url)

    # 1. Simulate ESP32 serial lines parsed & validated through gateway modules
    raw_lines = [
        '{"device_id":"gridguard-e2e","seq":1,"uptime_ms":2000,"ok":true,"voltage":246.4,"current":0.12,"power":20.0,"energy":0.01,"frequency":50.0,"pf":0.67}',
        '{"device_id":"gridguard-e2e","seq":2,"uptime_ms":4000,"ok":true,"voltage":246.5,"current":0.12,"power":20.1,"energy":0.01,"frequency":50.0,"pf":0.67}',
        '{"device_id":"gridguard-e2e","seq":3,"uptime_ms":6000,"ok":true,"voltage":185.0,"current":0.40,"power":65.0,"energy":0.011,"frequency":50.0,"pf":0.88}',
        '{"device_id":"gridguard-e2e","seq":4,"uptime_ms":8000,"ok":false,"event":"pzem_read_error"}',
    ]
    validator = ReadingValidator()
    validated = []
    for line in raw_lines:
        parsed = parse_serial_line(line)
        assert parsed.reading is not None
        validated.append(validator.validate(parsed.reading, source_mode="mock"))

    # 2. Run Phase 2 preprocessing + rolling features on captured rows
    raw_df = pd.DataFrame([v.__dict__ for v in validated])
    cleaned_df, summary = clean_telemetry_dataframe(raw_df)
    featured_df = extract_rolling_features(cleaned_df, FeatureConfig(windows_seconds=(5, 10, 30)))
    assert summary.valid_rows == 3
    assert summary.sensor_error_rows == 1
    assert "w10s_voltage_mean" in featured_df.columns

    # 3. Upload ESP32-style batch payload to FastAPI backend & verify ML + DB + dashboard APIs
    batch = {
        "device_id": "gridguard-e2e",
        "sent_uptime_ms": 10000,
        "buffered_dropped": 0,
        "readings": [
            {
                "seq": v.seq,
                "uptime_ms": v.uptime_ms,
                "ok": v.ok,
                "event": v.event,
                "voltage": v.voltage,
                "current": v.current,
                "power": v.power,
                "energy": v.energy,
                "frequency": v.frequency,
                "pf": v.power_factor,
            }
            for v in validated
        ],
    }

    with TestClient(create_app()) as client:
        res = client.post("/api/v1/readings/batch", json=batch)
        assert res.status_code == 201
        assert res.json()["accepted"] == 4

        # Network outage retry simulation: re-posting exact batch must ignore all 4 duplicates
        retry_res = client.post("/api/v1/readings/batch", json=batch)
        assert retry_res.status_code == 201
        assert retry_res.json()["accepted"] == 0
        assert retry_res.json()["duplicates_ignored"] == 4

        anomalies = client.get("/api/v1/anomalies?device_id=gridguard-e2e").json()
        assert any(a["event_category"] == "under_voltage" for a in anomalies)
        assert any(a["event_category"] == "sensor_communication_failure" for a in anomalies)

        # Device should be online immediately after upload
        dev_online = client.get("/api/v1/devices/gridguard-e2e/status").json()
        assert dev_online["connectivity_status"] == "online"

        # Simulate >30s device silence -> dashboard API reports offline
        with session_scope() as db:
            st = db.get(DeviceStatus, "gridguard-e2e")
            assert st is not None
            st.last_seen_at = datetime.now(timezone.utc) - timedelta(seconds=120)

        dev_offline = client.get("/api/v1/devices/gridguard-e2e/status").json()
        assert dev_offline["connectivity_status"] == "offline"
