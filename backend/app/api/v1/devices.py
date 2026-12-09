"""Device registration and live connectivity health endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import Settings, get_settings
from backend.app.core.security import verify_read_api_key
from backend.app.models.database import get_db
from backend.app.models.tables import Device, DeviceStatus
from backend.app.schemas.telemetry import DeviceSummaryOut

router = APIRouter(prefix="/devices", tags=["devices"])


def _resolve_connectivity(last_seen: datetime | None, threshold_s: int) -> str:
    if last_seen is None:
        return "offline"
    seen_utc = last_seen.replace(tzinfo=timezone.utc) if last_seen.tzinfo is None else last_seen
    age_s = (datetime.now(timezone.utc) - seen_utc).total_seconds()
    return "online" if age_s <= threshold_s else "offline"


def _to_device_summary(device: Device, st: DeviceStatus | None, threshold_s: int) -> DeviceSummaryOut:
    return DeviceSummaryOut(
        device_id=device.device_id,
        name=device.name,
        location=device.location,
        firmware_version=device.firmware_version,
        connectivity_status=_resolve_connectivity(st.last_seen_at if st else None, threshold_s),
        sensor_status=st.sensor_status if st else "unknown",
        last_seen_at=st.last_seen_at if st else None,
        last_seq=st.last_seq if st else None,
        last_uptime_ms=st.last_uptime_ms if st else None,
        last_data_quality=st.last_data_quality if st else None,
        packet_loss_count=st.packet_loss_count if st else 0,
        power_reset_count=st.power_reset_count if st else 0,
        buffered_dropped_total=st.buffered_dropped_total if st else 0,
    )


@router.get("", response_model=list[DeviceSummaryOut], dependencies=[Depends(verify_read_api_key)])
def list_devices(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[DeviceSummaryOut]:
    """List all registered devices with real-time connectivity and sensor health."""
    devices = list(db.scalars(select(Device).order_by(Device.device_id.asc())).all())
    statuses = {
        row.device_id: row
        for row in db.scalars(select(DeviceStatus)).all()
    }
    return [
        _to_device_summary(d, statuses.get(d.device_id), settings.device_offline_threshold_seconds)
        for d in devices
    ]


@router.get("/{device_id}/status", response_model=DeviceSummaryOut, dependencies=[Depends(verify_read_api_key)])
def get_device_status(
    device_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DeviceSummaryOut:
    """Return connectivity and last-seen details for a specific device."""
    device = db.scalar(select(Device).where(Device.device_id == device_id))
    if device is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Device '{device_id}' not found.",
        )
    st = db.scalar(select(DeviceStatus).where(DeviceStatus.device_id == device_id))
    return _to_device_summary(device, st, settings.device_offline_threshold_seconds)
