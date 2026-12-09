"""Idempotent telemetry ingestion and device-health tracking service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import math

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models.tables import Device, DeviceStatus, SensorReading
from backend.app.schemas.telemetry import ReadingItemIn

_DEDUP_REBOOT_WINDOW_SECONDS = 300.0


def classify_reading_quality(item: ReadingItemIn) -> str:
    """Assign `data_quality` without fabricating missing sensor measurements."""
    if not item.ok or (item.event or "") == "pzem_read_error":
        return "SENSOR_ERROR"
    if item.voltage is None or not math.isfinite(item.voltage):
        return "INVALID"

    vals = [item.voltage, item.current, item.power, item.energy, item.frequency, item.power_factor]
    if any(v is not None and (not math.isfinite(v) or v < 0.0) for v in vals):
        return "INVALID"
    if item.power_factor is not None and item.power_factor > 1.0:
        return "INVALID"

    if item.voltage < 50.0 or item.voltage > 300.0:
        return "OUT_OF_RANGE"
    if item.current is not None and item.current > 100.0:
        return "OUT_OF_RANGE"
    if item.power is not None and item.power > 26000.0:
        return "OUT_OF_RANGE"
    if item.frequency is not None and item.frequency != 0.0 and (item.frequency < 40.0 or item.frequency > 70.0):
        return "OUT_OF_RANGE"
    return "VALID"


def compute_corrected_power(voltage: float | None, power: float | None, v_ref: float = 230.0) -> float | None:
    """Normalize active power to 230V reference (`P * (V_ref / V)^2`) for resistive comparability."""
    if voltage is None or power is None or voltage <= 0.0:
        return None
    return round(float(power) * ((v_ref / float(voltage)) ** 2), 3)


def compute_dedup_key(
    device_id: str,
    item: ReadingItemIn,
    resolved_ts: datetime,
    include_timestamp_salt: bool = False,
) -> str:
    """Build deterministic deduplication key so retries never create duplicate rows."""
    if item.seq is not None and item.uptime_ms is not None and not include_timestamp_salt:
        raw = f"{device_id}:seq={item.seq}:uptime={item.uptime_ms}"
    elif item.seq is not None and item.uptime_ms is not None:
        raw = f"{device_id}:seq={item.seq}:uptime={item.uptime_ms}:ts={resolved_ts.astimezone(timezone.utc).isoformat()}"
    else:
        raw = f"{device_id}:ts={resolved_ts.astimezone(timezone.utc).isoformat()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:48]


def resolve_sample_timestamp(
    item: ReadingItemIn,
    received_at: datetime,
    sent_uptime_ms: int | None,
) -> datetime:
    """Resolve sample UTC timestamp from explicit timestamp or ESP32 batch uptime delta."""
    if item.timestamp is not None:
        ts = item.timestamp
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)

    if sent_uptime_ms is not None and item.uptime_ms is not None:
        age_ms = max(0, min(sent_uptime_ms - item.uptime_ms, 86_400_000))
        return received_at - timedelta(milliseconds=age_ms)
    return received_at


def _ensure_device(db: Session, device_id: str) -> Device:
    device = db.scalar(select(Device).where(Device.device_id == device_id))
    if device is not None:
        return device
    device = Device(device_id=device_id, name=device_id)
    try:
        with db.begin_nested():
            db.add(device)
            db.flush()
        return device
    except IntegrityError:
        existing = db.scalar(select(Device).where(Device.device_id == device_id))
        if existing is not None:
            return existing
        raise


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def ingest_readings(
    db: Session,
    device_id: str,
    items: list[ReadingItemIn],
    sent_uptime_ms: int | None = None,
    buffered_dropped: int = 0,
) -> tuple[list[int], int]:
    """Persist readings idempotently, update device status, and return `(inserted_ids, dup_count)`."""
    received_at = datetime.now(timezone.utc)
    _ensure_device(db, device_id)

    resolved: list[tuple[ReadingItemIn, datetime, str, str]] = []
    for item in items:
        ts = resolve_sample_timestamp(item, received_at, sent_uptime_ms)
        quality = classify_reading_quality(item)
        dedup_key = compute_dedup_key(device_id, item, ts)
        resolved.append((item, ts, quality, dedup_key))

    candidate_keys = [r[3] for r in resolved]
    existing_by_key: dict[str, datetime] = {
        key: _as_utc(ts)
        for key, ts in db.execute(
            select(SensorReading.dedup_key, SensorReading.timestamp).where(
                SensorReading.device_id == device_id,
                SensorReading.dedup_key.in_(candidate_keys),
            )
        ).all()
    }

    # If a key matches an old reading from a prior boot (>5 min apart), salt it so post-reboot
    # `(seq, uptime_ms)` counters do not silently collide with historical sessions.
    salted_resolved: list[tuple[ReadingItemIn, datetime, str, str]] = []
    salted_candidates: list[str] = []
    for item, ts, quality, dedup_key in resolved:
        existing_ts = existing_by_key.get(dedup_key)
        if (
            existing_ts is not None
            and item.seq is not None
            and item.uptime_ms is not None
            and abs((_as_utc(ts) - existing_ts).total_seconds()) > _DEDUP_REBOOT_WINDOW_SECONDS
        ):
            dedup_key = compute_dedup_key(device_id, item, ts, include_timestamp_salt=True)
            salted_candidates.append(dedup_key)
        salted_resolved.append((item, ts, quality, dedup_key))

    if salted_candidates:
        for key in db.scalars(
            select(SensorReading.dedup_key).where(
                SensorReading.device_id == device_id,
                SensorReading.dedup_key.in_(salted_candidates),
            )
        ).all():
            existing_by_key[key] = received_at

    inserted_rows: list[SensorReading] = []
    duplicates_ignored = 0
    seen_in_batch: set[str] = set()

    for item, ts, quality, dedup_key in salted_resolved:
        if dedup_key in existing_by_key or dedup_key in seen_in_batch:
            duplicates_ignored += 1
            continue
        seen_in_batch.add(dedup_key)

        is_error_row = quality in {"SENSOR_ERROR", "INVALID"}
        corr_power = None if is_error_row else compute_corrected_power(item.voltage, item.power)

        row = SensorReading(
            device_id=device_id,
            timestamp=ts,
            seq=item.seq,
            uptime_ms=item.uptime_ms,
            ok=item.ok,
            event=item.event,
            voltage=None if quality == "SENSOR_ERROR" else item.voltage,
            current=None if quality == "SENSOR_ERROR" else item.current,
            power=None if quality == "SENSOR_ERROR" else item.power,
            energy=None if quality == "SENSOR_ERROR" else item.energy,
            frequency=None if quality == "SENSOR_ERROR" else item.frequency,
            power_factor=None if quality == "SENSOR_ERROR" else item.power_factor,
            corrected_power=corr_power,
            data_quality=quality,
            event_label=item.event_label,
            dedup_key=dedup_key,
        )
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
            inserted_rows.append(row)
        except IntegrityError:
            duplicates_ignored += 1

    _update_device_status(db, device_id, received_at, inserted_rows, buffered_dropped)
    db.commit()
    return [r.id for r in inserted_rows], duplicates_ignored


def _update_device_status(
    db: Session,
    device_id: str,
    seen_at: datetime,
    inserted_rows: list[SensorReading],
    buffered_dropped: int,
) -> None:
    status_row = db.scalar(select(DeviceStatus).where(DeviceStatus.device_id == device_id))
    if status_row is None:
        status_row = DeviceStatus(
            device_id=device_id,
            last_seen_at=seen_at,
            connectivity_status="online",
            sensor_status="unknown",
            last_data_quality="VALID",
            buffered_dropped_total=0,
            packet_loss_count=0,
            power_reset_count=0,
        )
        try:
            with db.begin_nested():
                db.add(status_row)
                db.flush()
        except IntegrityError:
            status_row = db.scalar(select(DeviceStatus).where(DeviceStatus.device_id == device_id))
            if status_row is None:
                raise

    status_row.last_seen_at = seen_at
    status_row.connectivity_status = "online"
    status_row.updated_at = seen_at

    reset_seen = False
    for row in inserted_rows:
        if row.uptime_ms is not None and status_row.last_uptime_ms is not None:
            if row.uptime_ms < status_row.last_uptime_ms:
                status_row.power_reset_count += 1
                reset_seen = True
        elif row.seq is not None and status_row.last_seq is not None:
            if row.seq > status_row.last_seq + 1:
                status_row.packet_loss_count += row.seq - status_row.last_seq - 1
        if row.seq is not None and status_row.last_seq is not None and not reset_seen:
            if row.seq > status_row.last_seq + 1 and row.uptime_ms is not None and status_row.last_uptime_ms is not None:
                status_row.packet_loss_count += row.seq - status_row.last_seq - 1
        if row.seq is not None:
            status_row.last_seq = row.seq
        if row.uptime_ms is not None:
            status_row.last_uptime_ms = row.uptime_ms
        status_row.last_data_quality = row.data_quality
        status_row.sensor_status = "sensor_error" if row.data_quality == "SENSOR_ERROR" else "ok"

    if buffered_dropped > 0:
        if reset_seen or buffered_dropped < status_row.buffered_dropped_total:
            status_row.buffered_dropped_total += buffered_dropped
        else:
            status_row.buffered_dropped_total = max(status_row.buffered_dropped_total, buffered_dropped)
