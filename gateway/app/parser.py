"""Parser for ESP32 + PZEM-004T USB serial output.

The existing Arduino firmware (`arduino/iot-gridguard-arduino/iot-gridguard-arduino.ino`)
emits single-line JSON payloads mixed with human-readable diagnostic messages on USB
Serial at 115200 baud:

- Normal telemetry (`ok=true`):
  `{"device_id":"gridguard-node-1","seq":1,"uptime_ms":2000,"ok":true,"voltage":230.12,"current":0.345,"power":43.21,"energy":0.012,"frequency":50.0,"pf":0.54}`
- PZEM communication error (`ok=false`):
  `{"device_id":"gridguard-node-1","seq":2,"uptime_ms":4000,"ok":false,"event":"pzem_read_error"}`
- Diagnostic lines (boot banner, Wi-Fi progress/status, HTTP POST status, ROM boot logs).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from typing import Any, Literal

ParseKind = Literal["telemetry", "sensor_error", "diagnostic", "malformed", "empty"]

_DIAGNOSTIC_PREFIXES = (
    "GridGuard PZEM",
    "Connecting to Wi-Fi",
    "Connecting to 2.4 GHz Wi-Fi",
    "Wi-Fi connected",
    "Wi-Fi connection ",
    "POST ",
    "HTTP begin() failed",
    "PZEM read error (NaN)",
    "Mode: ",
    "ets ",
    "rst:",
    "configsip:",
    "clk_drv:",
    "mode:",
    "load:",
    "entry ",
)


@dataclass(frozen=True)
class ParsedReading:
    """Structured representation of one parsed ESP32 serial JSON message."""

    timestamp_utc: str
    device_id: str | None
    seq: int | None
    uptime_ms: int | None
    ok: bool | None
    event: str | None
    voltage: float | None
    current: float | None
    power: float | None
    energy: float | None
    frequency: float | None
    pf: float | None
    raw_line: str


@dataclass(frozen=True)
class ParseResult:
    """Result of classifying and parsing a single line received from serial."""

    kind: ParseKind
    reading: ParsedReading | None = None
    error: str | None = None
    raw_line: str = ""


def utc_now_iso() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def _coerce_optional_float(value: Any, field_name: str) -> float | None:
    """Convert a JSON numeric value to float, preserving None and rejecting booleans."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Field '{field_name}' must be numeric, got {type(value).__name__}")
    return float(value)


def _coerce_optional_int(value: Any, field_name: str) -> int | None:
    """Convert a JSON integer value to int, preserving None and rejecting booleans."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Field '{field_name}' must be an integer, got {type(value).__name__}")
    return int(value)


def _is_diagnostic_line(stripped: str) -> bool:
    """Return True if the line matches known ESP32 diagnostic or boot log output."""
    if all(ch == "." for ch in stripped):
        return True
    return any(stripped.startswith(prefix) for prefix in _DIAGNOSTIC_PREFIXES)


def _extract_json_candidate(stripped: str) -> str | None:
    """Extract a JSON object substring when dot-progress precedes a JSON payload.

    In `iot-gridguard-arduino.ino`, `Serial.print('.')` during Wi-Fi attempts may
    precede a line if a newline was missed after reset/reconnect.
    """
    if stripped.startswith("{"):
        return stripped
    first_brace = stripped.find("{")
    if first_brace > 0 and all(ch in ". \t" for ch in stripped[:first_brace]):
        return stripped[first_brace:]
    return None


def parse_serial_line(line: str, timestamp_utc: str | None = None) -> ParseResult:
    """Parse one raw serial line into a `ParseResult` with an attached UTC timestamp."""
    raw_line = line.rstrip("\r\n")
    # ESP32 UART init on USB connect emits leading/standalone NUL (\x00) break bytes.
    stripped = raw_line.strip("\x00 \t")
    if not stripped:
        return ParseResult(kind="empty", raw_line=raw_line)

    json_candidate = _extract_json_candidate(stripped)
    if json_candidate is None:
        if _is_diagnostic_line(stripped):
            return ParseResult(kind="diagnostic", raw_line=raw_line)
        return ParseResult(
            kind="malformed",
            error="Unrecognized non-JSON line",
            raw_line=raw_line,
        )

    try:
        payload = json.loads(json_candidate)
    except json.JSONDecodeError as exc:
        return ParseResult(
            kind="malformed",
            error=f"Invalid JSON: {exc.msg}",
            raw_line=raw_line,
        )

    if not isinstance(payload, dict):
        return ParseResult(
            kind="malformed",
            error="JSON payload must be an object",
            raw_line=raw_line,
        )

    ts = timestamp_utc or utc_now_iso()

    try:
        device_id_raw = payload.get("device_id")
        device_id = str(device_id_raw).strip() if device_id_raw is not None else None
        if device_id == "":
            device_id = None

        ok_raw = payload.get("ok")
        if ok_raw is not None and not isinstance(ok_raw, bool):
            raise ValueError(f"Field 'ok' must be boolean, got {type(ok_raw).__name__}")

        event_raw = payload.get("event")
        event = str(event_raw).strip() if event_raw is not None else None

        reading = ParsedReading(
            timestamp_utc=ts,
            device_id=device_id,
            seq=_coerce_optional_int(payload.get("seq"), "seq"),
            uptime_ms=_coerce_optional_int(payload.get("uptime_ms"), "uptime_ms"),
            ok=ok_raw,
            event=event,
            voltage=_coerce_optional_float(payload.get("voltage"), "voltage"),
            current=_coerce_optional_float(payload.get("current"), "current"),
            power=_coerce_optional_float(payload.get("power"), "power"),
            energy=_coerce_optional_float(payload.get("energy"), "energy"),
            frequency=_coerce_optional_float(payload.get("frequency"), "frequency"),
            pf=_coerce_optional_float(payload.get("pf"), "pf"),
            raw_line=raw_line,
        )
    except ValueError as exc:
        return ParseResult(kind="malformed", error=str(exc), raw_line=raw_line)

    kind: ParseKind = "sensor_error" if reading.ok is False else "telemetry"
    return ParseResult(kind=kind, reading=reading, raw_line=raw_line)
