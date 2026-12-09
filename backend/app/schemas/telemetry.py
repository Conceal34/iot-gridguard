"""Pydantic v2 schemas for telemetry ingestion, queries, analytics, anomalies, and ML."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ReadingItemIn(BaseModel):
    """Single measurement item sent directly or inside an ESP32 Wi-Fi batch."""

    device_id: str | None = Field(default=None, max_length=64)
    timestamp: datetime | None = None
    seq: int | None = Field(default=None, ge=0)
    uptime_ms: int | None = Field(default=None, ge=0)
    ok: bool = True
    event: str | None = Field(default=None, max_length=64)
    voltage: float | None = None
    current: float | None = None
    power: float | None = None
    energy: float | None = None
    frequency: float | None = None
    pf: float | None = None
    power_factor: float | None = None
    event_label: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _normalize_pf(self) -> ReadingItemIn:
        if self.power_factor is None and self.pf is not None:
            self.power_factor = self.pf
        return self


class SingleReadingIn(ReadingItemIn):
    """Payload for `POST /api/v1/readings`."""

    device_id: str = Field(min_length=1, max_length=64)


class BatchReadingsIn(BaseModel):
    """Payload for `POST /api/v1/readings/batch` from ESP32 Wi-Fi firmware."""

    device_id: str = Field(min_length=1, max_length=64)
    sent_uptime_ms: int | None = Field(default=None, ge=0)
    buffered_dropped: int = Field(default=0, ge=0)
    readings: list[ReadingItemIn] = Field(min_length=1, max_length=100)


class IngestResponse(BaseModel):
    """Response confirming stored readings and non-blocking inference scheduling."""

    accepted: int
    duplicates_ignored: int
    reading_ids: list[int]
    inference_scheduled: bool = True


class ReadingOut(BaseModel):
    """Serialized sensor reading returned by API endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    device_id: str
    timestamp: datetime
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
    corrected_power: float | None
    data_quality: str
    event_label: str | None


class InferenceSummaryOut(BaseModel):
    """Latest inference result joined on demand."""

    model_config = ConfigDict(from_attributes=True)

    reading_id: int
    device_id: str
    evaluated_at: datetime
    is_anomaly: bool
    sensor_fault: bool
    anomaly_score: float | None
    event_category: str
    detection_method: str
    model_version: str
    experimental: bool
    explanation: str


class LatestReadingOut(BaseModel):
    """Latest measurement plus its inference state (if already processed)."""

    reading: ReadingOut
    inference: InferenceSummaryOut | None = None


class FeatureContributionOut(BaseModel):
    """Feature deviation contribution relative to training baseline."""

    feature: str
    observed: float
    baseline_mean: float
    z_score: float
    direction: str
    display_name: str | None = None
    unit: str | None = None
    regime: str | None = None
    score_delta: float | None = None


class AnomalyEventOut(BaseModel):
    """Detected anomaly or sensor fault event record with explainability details."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    reading_id: int
    device_id: str
    event_timestamp: datetime
    event_category: str
    detection_method: str
    severity: str
    anomaly_score: float | None
    model_version: str | None
    confirmed_label: str | None
    explanation: str
    triggered_rules: list[str] = Field(default_factory=list)
    feature_contributions: list[FeatureContributionOut] = Field(default_factory=list)
    supporting_reading: ReadingOut | None = None


class ConfirmLabelIn(BaseModel):
    """Request body to confirm a ground-truth label on an anomaly event."""

    confirmed_label: str = Field(min_length=1, max_length=64)


class DeviceSummaryOut(BaseModel):
    """Device identity combined with real-time connectivity & sensor health."""

    device_id: str
    name: str
    location: str | None
    firmware_version: str | None
    connectivity_status: str
    sensor_status: str
    last_seen_at: datetime | None
    last_seq: int | None
    last_uptime_ms: int | None
    last_data_quality: str | None
    packet_loss_count: int = 0
    power_reset_count: int = 0
    buffered_dropped_total: int = 0


class MetricStatsOut(BaseModel):
    """Summary statistics for a single electrical column."""

    count: int
    mean: float | None
    std: float | None
    min: float | None
    max: float | None


class AnalyticsSummaryOut(BaseModel):
    """Aggregate summary across historical readings."""

    device_id: str | None
    total_readings: int
    valid_readings: int
    sensor_error_readings: int
    anomaly_events_count: int
    voltage: MetricStatsOut
    current: MetricStatsOut
    power: MetricStatsOut
    energy_latest_kwh: float | None
    frequency: MetricStatsOut
    power_factor: MetricStatsOut


class MLPredictIn(BaseModel):
    """Direct ML inference request payload."""

    device_id: str = Field(default="manual-probe", max_length=64)
    ok: bool = True
    event: str | None = Field(default=None, max_length=64)
    data_quality: str = Field(default="VALID", max_length=32)
    voltage: float | None = Field(default=None, ge=0.0, le=500.0)
    current: float | None = Field(default=None, ge=0.0, le=200.0)
    power: float | None = Field(default=None, ge=0.0, le=50000.0)
    frequency: float | None = Field(default=None, ge=0.0, le=100.0)
    pf: float | None = Field(default=None, ge=0.0, le=1.0)
    power_factor: float | None = Field(default=None, ge=0.0, le=1.0)
    w10s_voltage_std: float | None = None
    w10s_power_mean: float | None = None
    w10s_power_std: float | None = None
    w10s_voltage_roc: float | None = None
    w10s_power_roc: float | None = None
    w10s_current_mean: float | None = None
    w10s_current_roc: float | None = None
    w30s_power_mean: float | None = None
    w30s_current_mean: float | None = None
    power_roc_1step: float | None = None
    current_roc_1step: float | None = None

    @model_validator(mode="after")
    def _normalize_pf(self) -> MLPredictIn:
        if self.power_factor is None and self.pf is not None:
            self.power_factor = self.pf
        return self


class MLPredictOut(BaseModel):
    """ML prediction response."""

    is_anomaly: bool
    sensor_fault: bool
    anomaly_score: float | None
    event_category: str
    detection_method: str
    severity: str
    model_version: str
    experimental: bool
    triggered_rules: list[str]
    explanation: str
    feature_contributions: list[FeatureContributionOut] = Field(default_factory=list)


class MLStatusOut(BaseModel):
    """ML subsystem availability, versions, and recorded model versions."""

    rule_detector: dict[str, Any]
    isolation_forest: dict[str, Any]
    random_forest: dict[str, Any]
    recorded_versions: list[dict[str, Any]]
