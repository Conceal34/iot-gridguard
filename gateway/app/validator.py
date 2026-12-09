"""Measurement validation and quality-tagging for parsed ESP32 readings."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Literal

from .parser import ParsedReading, utc_now_iso

DataQuality = Literal["VALID", "SENSOR_ERROR", "OUT_OF_RANGE", "INVALID", "MALFORMED"]


@dataclass(frozen=True)
class ValidationConfig:
    """Configurable sanity bounds for PZEM-004T-100A (v4.0) measurements."""

    min_voltage_v: float = 50.0
    max_voltage_v: float = 300.0
    max_current_a: float = 100.0
    max_power_w: float = 26000.0
    min_frequency_hz: float = 40.0
    max_frequency_hz: float = 70.0


@dataclass(frozen=True)
class ValidatedRecord:
    """Normalized gateway record with UTC timestamp and explicit quality status."""

    timestamp_utc: str
    device_id: str
    seq: int | None
    uptime_ms: int | None
    ok: bool
    event: str | None
    voltage: float | None
    current: float | None
    power: float | None
    energy: float | None
    frequency: float | None
    power_factor: float | None
    data_quality: DataQuality
    validation_notes: str
    source_mode: str


class ReadingValidator:
    """Validate parsed readings and track per-device sequence and uptime continuity."""

    def __init__(self, config: ValidationConfig | None = None) -> None:
        self.config = config or ValidationConfig()
        self._last_seq: dict[str, int] = {}
        self._last_uptime: dict[str, int] = {}

    def _track_continuity(self, reading: ParsedReading) -> list[str]:
        """Track sequence gaps and uptime resets without rejecting valid packets."""
        notes: list[str] = []
        if not reading.device_id:
            return notes

        if reading.seq is not None:
            prev_seq = self._last_seq.get(reading.device_id)
            if prev_seq is not None and reading.seq > prev_seq + 1:
                notes.append(f"seq_gap:{prev_seq}->{reading.seq}")
            elif prev_seq is not None and reading.seq <= prev_seq:
                notes.append(f"seq_reset:{prev_seq}->{reading.seq}")
            self._last_seq[reading.device_id] = reading.seq

        if reading.uptime_ms is not None:
            prev_uptime = self._last_uptime.get(reading.device_id)
            if prev_uptime is not None and reading.uptime_ms < prev_uptime:
                notes.append(f"node_power_reset:{prev_uptime}->{reading.uptime_ms}")
            self._last_uptime[reading.device_id] = reading.uptime_ms

        return notes

    def validate(self, reading: ParsedReading, source_mode: str = "serial") -> ValidatedRecord:
        """Validate one `ParsedReading` and assign a `data_quality` classification."""
        notes = self._track_continuity(reading)
        device_id = reading.device_id or "unknown-device"

        if reading.device_id is None:
            notes.append("missing_device_id")
            return self._build_record(reading, device_id, False, "INVALID", notes, source_mode)

        if reading.ok is None:
            notes.append("missing_ok_flag")
            return self._build_record(reading, device_id, False, "INVALID", notes, source_mode)

        if reading.ok is False:
            notes.append(reading.event or "sensor_error")
            return self._build_record(reading, device_id, False, "SENSOR_ERROR", notes, source_mode)

        numeric_fields = {
            "voltage": reading.voltage,
            "current": reading.current,
            "power": reading.power,
            "energy": reading.energy,
            "frequency": reading.frequency,
            "pf": reading.pf,
        }

        if reading.voltage is None:
            notes.append("missing_voltage")
            return self._build_record(reading, device_id, True, "INVALID", notes, source_mode)

        invalid_reasons: list[str] = []
        for name, val in numeric_fields.items():
            if val is None:
                continue
            if not math.isfinite(val):
                invalid_reasons.append(f"non_finite_{name}")
            elif val < 0:
                invalid_reasons.append(f"negative_{name}")

        if reading.pf is not None and math.isfinite(reading.pf) and reading.pf > 1.0:
            invalid_reasons.append("pf_above_1")

        if invalid_reasons:
            notes.extend(invalid_reasons)
            return self._build_record(reading, device_id, True, "INVALID", notes, source_mode)

        range_reasons = self._check_physical_bounds(reading)
        if range_reasons:
            notes.extend(range_reasons)
            return self._build_record(reading, device_id, True, "OUT_OF_RANGE", notes, source_mode)

        return self._build_record(reading, device_id, True, "VALID", notes, source_mode)

    def _check_physical_bounds(self, reading: ParsedReading) -> list[str]:
        """Check finite non-negative measurements against PZEM-004T operating bounds."""
        reasons: list[str] = []
        cfg = self.config

        if reading.voltage is not None and (
            reading.voltage < cfg.min_voltage_v or reading.voltage > cfg.max_voltage_v
        ):
            reasons.append(f"voltage_out_of_range:{reading.voltage}")
        if reading.current is not None and reading.current > cfg.max_current_a:
            reasons.append(f"current_out_of_range:{reading.current}")
        if reading.power is not None and reading.power > cfg.max_power_w:
            reasons.append(f"power_out_of_range:{reading.power}")
        # Frequency of 0.0 occurs when firmware zeroes a partial NaN register read.
        if reading.frequency is not None and reading.frequency != 0.0 and (
            reading.frequency < cfg.min_frequency_hz or reading.frequency > cfg.max_frequency_hz
        ):
            reasons.append(f"frequency_out_of_range:{reading.frequency}")
        return reasons

    @staticmethod
    def _build_record(
        reading: ParsedReading,
        device_id: str,
        ok: bool,
        quality: DataQuality,
        notes: list[str],
        source_mode: str,
    ) -> ValidatedRecord:
        return ValidatedRecord(
            timestamp_utc=reading.timestamp_utc,
            device_id=device_id,
            seq=reading.seq,
            uptime_ms=reading.uptime_ms,
            ok=ok,
            event=reading.event,
            voltage=reading.voltage,
            current=reading.current,
            power=reading.power,
            energy=reading.energy,
            frequency=reading.frequency,
            power_factor=reading.pf,
            data_quality=quality,
            validation_notes=";".join(notes),
            source_mode=source_mode,
        )


def build_malformed_record(
    error: str,
    source_mode: str = "serial",
    timestamp_utc: str | None = None,
    device_id: str = "unknown-device",
) -> ValidatedRecord:
    """Create an explicit `MALFORMED` record so invalid serial lines remain auditable."""
    return ValidatedRecord(
        timestamp_utc=timestamp_utc or utc_now_iso(),
        device_id=device_id,
        seq=None,
        uptime_ms=None,
        ok=False,
        event="malformed_serial_line",
        voltage=None,
        current=None,
        power=None,
        energy=None,
        frequency=None,
        power_factor=None,
        data_quality="MALFORMED",
        validation_notes=error,
        source_mode=source_mode,
    )
