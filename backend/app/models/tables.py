"""Normalized 6-table relational schema for GridGuard telemetry, anomalies, devices, and ML."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.models.database import Base


def utc_now() -> datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


class Device(Base):
    """Registered IoT monitoring device."""

    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    location: Mapped[str | None] = mapped_column(String(120), nullable=True)
    firmware_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    status: Mapped[DeviceStatus | None] = relationship(back_populates="device", uselist=False)


class SensorReading(Base):
    """Individual electrical measurement or sensor status packet."""

    __tablename__ = "sensor_readings"
    __table_args__ = (
        UniqueConstraint("device_id", "dedup_key", name="uq_readings_device_dedup"),
        Index("ix_sensor_readings_device_ts", "device_id", "timestamp"),
        Index("ix_sensor_readings_ts", "timestamp"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("devices.device_id", ondelete="CASCADE"), nullable=False
    )
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uptime_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    event: Mapped[str | None] = mapped_column(String(64), nullable=True)

    voltage: Mapped[float | None] = mapped_column(Float, nullable=True)
    current: Mapped[float | None] = mapped_column(Float, nullable=True)
    power: Mapped[float | None] = mapped_column(Float, nullable=True)
    energy: Mapped[float | None] = mapped_column(Float, nullable=True)
    frequency: Mapped[float | None] = mapped_column(Float, nullable=True)
    power_factor: Mapped[float | None] = mapped_column(Float, nullable=True)
    corrected_power: Mapped[float | None] = mapped_column(Float, nullable=True)

    data_quality: Mapped[str] = mapped_column(String(32), nullable=False, default="VALID")
    event_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dedup_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class AnomalyEvent(Base):
    """Detected electrical anomaly or sensor communication event."""

    __tablename__ = "anomaly_events"
    __table_args__ = (
        Index("ix_anomaly_events_device_ts", "device_id", "event_timestamp"),
        Index("ix_anomaly_events_ts", "event_timestamp"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reading_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sensor_readings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("devices.device_id", ondelete="CASCADE"), nullable=False
    )
    event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_category: Mapped[str] = mapped_column(String(64), nullable=False)
    detection_method: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    anomaly_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirmed_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ModelVersion(Base):
    """Registered ML model version metadata and evaluation metrics."""

    __tablename__ = "model_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    experimental: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    training_samples: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metrics_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifact_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class InferenceResult(Base):
    """Per-reading ML and rule inference output."""

    __tablename__ = "inference_results"
    __table_args__ = (
        Index("ix_inference_results_device_eval", "device_id", "evaluated_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reading_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sensor_readings.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    device_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("devices.device_id", ondelete="CASCADE"), nullable=False
    )
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    is_anomaly: Mapped[bool] = mapped_column(Boolean, nullable=False)
    sensor_fault: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    anomaly_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    event_category: Mapped[str] = mapped_column(String(64), nullable=False)
    detection_method: Mapped[str] = mapped_column(String(32), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    experimental: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)


class DeviceStatus(Base):
    """Latest connectivity, packet-loss, and sensor-health snapshot per device."""

    __tablename__ = "device_status"

    device_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("devices.device_id", ondelete="CASCADE"), primary_key=True
    )
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_uptime_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    connectivity_status: Mapped[str] = mapped_column(String(24), nullable=False, default="online")
    sensor_status: Mapped[str] = mapped_column(String(24), nullable=False, default="ok")
    last_data_quality: Mapped[str] = mapped_column(String(32), nullable=False, default="VALID")
    buffered_dropped_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    packet_loss_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    power_reset_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    device: Mapped[Device] = relationship(back_populates="status")
