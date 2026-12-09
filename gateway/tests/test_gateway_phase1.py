"""Automated unit and integration tests for GridGuard Phase 1 Python serial gateway."""

from __future__ import annotations

import csv
import io
from pathlib import Path
import sys
import threading
from types import SimpleNamespace

from serial import SerialException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.data_logger import CSV_COLUMNS, CsvDataLogger  # noqa: E402
from app.main import run_gateway  # noqa: E402
from app.parser import parse_serial_line  # noqa: E402
from app.serial_reader import (  # noqa: E402
    ESP32SerialReader,
    MockSerialReader,
    auto_detect_port,
)
from app.validator import ReadingValidator  # noqa: E402


def test_parse_valid_telemetry_and_diagnostics() -> None:
    line = (
        '{"device_id":"gridguard-node-1","seq":3,"uptime_ms":6000,"ok":true,'
        '"voltage":230.12,"current":0.345,"power":43.21,"energy":0.012,'
        '"frequency":50.0,"pf":0.54}\r\n'
    )
    res = parse_serial_line(line, timestamp_utc="2026-12-06T18:00:00+00:00")
    assert res.kind == "telemetry"
    assert res.reading is not None
    assert res.reading.device_id == "gridguard-node-1"
    assert res.reading.seq == 3
    assert res.reading.voltage == 230.12
    assert res.reading.pf == 0.54

    for diag in [
        "GridGuard PZEM-004T-100A (v4.0) Wi-Fi Node",
        "Mode: USB Serial Gateway (Wi-Fi OFF)",
        "Mode: Standalone Wi-Fi (no USB gateway detected)",
        'Connecting to Wi-Fi "TEST"',
        ".......",
        "POST 200 (ok)",
        "PZEM read error (NaN); reporting event to cloud.",
    ]:
        assert parse_serial_line(diag).kind == "diagnostic"


def test_parse_sensor_error_dot_prefix_and_malformed() -> None:
    err_line = (
        '....{"device_id":"gridguard-node-1","seq":4,"uptime_ms":8000,'
        '"ok":false,"event":"pzem_read_error"}'
    )
    err_res = parse_serial_line(err_line)
    assert err_res.kind == "sensor_error"
    assert err_res.reading is not None
    assert err_res.reading.ok is False
    assert err_res.reading.event == "pzem_read_error"

    bad_json = parse_serial_line('{"device_id":"gridguard-node-1","voltage":')
    assert bad_json.kind == "malformed"

    bad_type = parse_serial_line('{"device_id":"gridguard-node-1","ok":"yes"}')
    assert bad_type.kind == "malformed"

    unknown_text = parse_serial_line("RANDOM_GARBAGE_BYTES")
    assert unknown_text.kind == "malformed"

    assert parse_serial_line("\x00\n").kind == "empty"
    assert parse_serial_line("\x00GridGuard PZEM-004T-100A (v4.0) Wi-Fi Node\n").kind == "diagnostic"
    assert parse_serial_line('{"voltage":\x00123}').kind == "malformed"


def test_validator_quality_and_continuity() -> None:
    validator = ReadingValidator()

    r1 = parse_serial_line(
        '{"device_id":"node-1","seq":1,"uptime_ms":2000,"ok":true,'
        '"voltage":230.0,"current":0.5,"power":115.0,"energy":0.01,"frequency":50.0,"pf":1.0}'
    ).reading
    assert r1 is not None
    v1 = validator.validate(r1)
    assert v1.data_quality == "VALID"
    assert v1.validation_notes == ""

    r_err = parse_serial_line(
        '{"device_id":"node-1","seq":3,"uptime_ms":1000,"ok":false,"event":"pzem_read_error"}'
    ).reading
    assert r_err is not None
    v_err = validator.validate(r_err)
    assert v_err.data_quality == "SENSOR_ERROR"
    assert "seq_gap:1->3" in v_err.validation_notes
    assert "node_power_reset:2000->1000" in v_err.validation_notes

    r_oor = parse_serial_line(
        '{"device_id":"node-1","seq":4,"uptime_ms":3000,"ok":true,'
        '"voltage":345.0,"current":0.5,"power":100.0,"energy":0.01,"frequency":50.0,"pf":0.8}'
    ).reading
    assert r_oor is not None
    assert validator.validate(r_oor).data_quality == "OUT_OF_RANGE"

    r_bad = parse_serial_line(
        '{"device_id":"node-1","seq":5,"uptime_ms":5000,"ok":true,'
        '"voltage":230.0,"current":-0.2,"power":10.0,"energy":0.01,"frequency":50.0,"pf":1.2}'
    ).reading
    assert r_bad is not None
    v_bad = validator.validate(r_bad)
    assert v_bad.data_quality == "INVALID"
    assert "negative_current" in v_bad.validation_notes
    assert "pf_above_1" in v_bad.validation_notes


def test_auto_detect_port_prefers_esp32(monkeypatch) -> None:
    fake_ports = [
        SimpleNamespace(device="COM1", description="Communications Port (COM1)", manufacturer="", hwid="", vid=None, pid=None),
        SimpleNamespace(device="COM5", description="Silicon Labs CP210x USB to UART Bridge", manufacturer="Silicon Labs", hwid="USB", vid=0x10C4, pid=0xEA60),
    ]
    monkeypatch.setattr("app.serial_reader.list_ports.comports", lambda: fake_ports)
    assert auto_detect_port("auto") == "COM5"
    assert auto_detect_port("COM9") == "COM9"


def test_serial_reader_reconnects_after_disconnect() -> None:
    stop_event = threading.Event()
    attempts = {"count": 0}

    written: list[bytes] = []

    class FakeConn:
        def __init__(self, lines: list[bytes], fail_after: bool = False) -> None:
            self._lines = list(lines)
            self._fail_after = fail_after

        def write(self, data: bytes) -> int:
            written.append(data)
            return len(data)

        def readline(self) -> bytes:
            if self._lines:
                return self._lines.pop(0)
            if self._fail_after:
                raise SerialException("USB unplugged")
            stop_event.set()
            return b""

        def close(self) -> None:
            pass

    def fake_factory(port: str, baudrate: int, timeout: float):
        attempts["count"] += 1
        if attempts["count"] == 1:
            return FakeConn(
                [b'{"device_id":"node-1","seq":1,"uptime_ms":2000,"ok":true,"voltage":230.0}\n'],
                fail_after=True,
            )
        return FakeConn(
            [b'{"device_id":"node-1","seq":2,"uptime_ms":4000,"ok":true,"voltage":231.0}\n'],
            fail_after=False,
        )

    reader = ESP32SerialReader(
        port="COM5",
        reconnect_initial_s=0.01,
        reconnect_max_s=0.02,
        stop_event=stop_event,
        serial_factory=fake_factory,
        port_detector=lambda p: p,
    )
    received = list(reader.iter_lines())
    assert attempts["count"] == 2
    assert len(received) == 2
    assert written.count(b"MODE:USB\n") >= 2


def test_end_to_end_gateway_with_mock_and_faults(tmp_path: Path) -> None:
    csv_path = tmp_path / "mock_capture.csv"
    terminal_buf = io.StringIO()
    reader = MockSerialReader(interval_s=0.001, inject_faults=True, seed=7)

    with CsvDataLogger(csv_path) as csv_logger:
        stats = run_gateway(
            reader=reader,
            csv_logger=csv_logger,
            max_records=12,
            output_stream=terminal_buf,
        )

    assert stats.total_records_logged == 12
    assert stats.valid_records >= 1
    assert stats.sensor_errors >= 1
    assert stats.malformed_lines >= 1
    assert "[MOCK]" in terminal_buf.getvalue()

    with csv_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    assert len(rows) == 12
    assert list(rows[0].keys()) == CSV_COLUMNS
    assert all(row["timestamp_utc"] for row in rows)
    assert all(row["data_quality"] in {"VALID", "SENSOR_ERROR", "MALFORMED"} for row in rows)
    assert all(row["source_mode"] == "mock" for row in rows)


def test_gateway_mode_a_backend_forwarding_dedup_and_retry(tmp_path: Path) -> None:
    from app.backend_client import BackendBatchForwarder

    csv_path = tmp_path / "mode_a.csv"
    terminal_buf = io.StringIO()
    sent_payloads: list[tuple[str, dict, str]] = []
    attempts = {"n": 0}

    def fake_post(url: str, payload: dict, api_key: str, _timeout: float) -> tuple[int, dict]:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("Simulated backend outage")
        sent_payloads.append((url, payload, api_key))
        return 201, {"accepted": len(payload["readings"]), "duplicates_ignored": 0}

    forwarder = BackendBatchForwarder(
        backend_url="http://127.0.0.1:8000",
        api_key="test-gw-key",
        batch_size=3,
        event_label="normal_idle",
        post_fn=fake_post,
    )
    reader = MockSerialReader(interval_s=0.001, inject_faults=True, seed=7)

    with CsvDataLogger(csv_path) as csv_logger:
        stats = run_gateway(
            reader=reader,
            csv_logger=csv_logger,
            max_records=10,
            output_stream=terminal_buf,
            forwarder=forwarder,
        )

    assert stats.total_records_logged == 10
    assert forwarder.failed_flushes == 1
    assert forwarder.batches_sent >= 1
    forwarded_count = sum(len(p[1]["readings"]) for p in sent_payloads)
    assert forwarded_count == stats.total_records_logged - stats.malformed_lines
    assert sent_payloads[0][0].endswith("/api/v1/readings/batch")
    assert sent_payloads[0][2] == "test-gw-key"
    assert sent_payloads[0][1]["readings"][0]["event_label"] == "normal_idle"

    # Re-enqueuing an identical validated record must be suppressed by gateway dedup.
    dup_rec = ReadingValidator().validate(
        parse_serial_line(
            '{"device_id":"gridguard-node-1","seq":999,"uptime_ms":999000,"ok":true,"voltage":230.0}'
        ).reading
    )
    assert forwarder.enqueue(dup_rec) is True
    assert forwarder.enqueue(dup_rec) is False
    assert forwarder.duplicates_ignored >= 1
