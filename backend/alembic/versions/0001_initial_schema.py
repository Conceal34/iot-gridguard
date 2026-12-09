"""Initial 6-table GridGuard schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-07 01:05:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "devices",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("location", sa.String(length=120), nullable=True),
        sa.Column("firmware_version", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("device_id"),
    )
    op.create_index("ix_devices_device_id", "devices", ["device_id"], unique=True)

    op.create_table(
        "model_versions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("model_name", sa.String(length=64), nullable=False),
        sa.Column("model_version", sa.String(length=64), nullable=False),
        sa.Column("experimental", sa.Boolean(), nullable=False),
        sa.Column("training_samples", sa.Integer(), nullable=False),
        sa.Column("metrics_json", sa.Text(), nullable=True),
        sa.Column("artifact_path", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("model_version"),
    )

    op.create_table(
        "sensor_readings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=True),
        sa.Column("uptime_ms", sa.BigInteger(), nullable=True),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("event", sa.String(length=64), nullable=True),
        sa.Column("voltage", sa.Float(), nullable=True),
        sa.Column("current", sa.Float(), nullable=True),
        sa.Column("power", sa.Float(), nullable=True),
        sa.Column("energy", sa.Float(), nullable=True),
        sa.Column("frequency", sa.Float(), nullable=True),
        sa.Column("power_factor", sa.Float(), nullable=True),
        sa.Column("corrected_power", sa.Float(), nullable=True),
        sa.Column("data_quality", sa.String(length=32), nullable=False),
        sa.Column("event_label", sa.String(length=64), nullable=True),
        sa.Column("dedup_key", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.device_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("device_id", "dedup_key", name="uq_readings_device_dedup"),
    )
    op.create_index("ix_sensor_readings_device_ts", "sensor_readings", ["device_id", "timestamp"])
    op.create_index("ix_sensor_readings_ts", "sensor_readings", ["timestamp"])

    op.create_table(
        "anomaly_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("reading_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("event_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_category", sa.String(length=64), nullable=False),
        sa.Column("detection_method", sa.String(length=32), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("anomaly_score", sa.Float(), nullable=True),
        sa.Column("model_version", sa.String(length=64), nullable=True),
        sa.Column("confirmed_label", sa.String(length=64), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.device_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reading_id"], ["sensor_readings.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_anomaly_events_device_ts", "anomaly_events", ["device_id", "event_timestamp"])
    op.create_index("ix_anomaly_events_reading_id", "anomaly_events", ["reading_id"])
    op.create_index("ix_anomaly_events_ts", "anomaly_events", ["event_timestamp"])

    op.create_table(
        "inference_results",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("reading_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_anomaly", sa.Boolean(), nullable=False),
        sa.Column("sensor_fault", sa.Boolean(), nullable=False),
        sa.Column("anomaly_score", sa.Float(), nullable=True),
        sa.Column("event_category", sa.String(length=64), nullable=False),
        sa.Column("detection_method", sa.String(length=32), nullable=False),
        sa.Column("model_version", sa.String(length=64), nullable=False),
        sa.Column("experimental", sa.Boolean(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.device_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reading_id"], ["sensor_readings.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reading_id"),
    )
    op.create_index("ix_inference_results_device_eval", "inference_results", ["device_id", "evaluated_at"])

    op.create_table(
        "device_status",
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seq", sa.Integer(), nullable=True),
        sa.Column("last_uptime_ms", sa.BigInteger(), nullable=True),
        sa.Column("connectivity_status", sa.String(length=24), nullable=False),
        sa.Column("sensor_status", sa.String(length=24), nullable=False),
        sa.Column("last_data_quality", sa.String(length=32), nullable=False),
        sa.Column("buffered_dropped_total", sa.Integer(), nullable=False),
        sa.Column("packet_loss_count", sa.Integer(), nullable=False),
        sa.Column("power_reset_count", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.device_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("device_id"),
    )


def downgrade() -> None:
    op.drop_table("device_status")
    op.drop_index("ix_inference_results_device_eval", table_name="inference_results")
    op.drop_table("inference_results")
    op.drop_index("ix_anomaly_events_ts", table_name="anomaly_events")
    op.drop_index("ix_anomaly_events_reading_id", table_name="anomaly_events")
    op.drop_index("ix_anomaly_events_device_ts", table_name="anomaly_events")
    op.drop_table("anomaly_events")
    op.drop_index("ix_sensor_readings_ts", table_name="sensor_readings")
    op.drop_index("ix_sensor_readings_device_ts", table_name="sensor_readings")
    op.drop_table("sensor_readings")
    op.drop_table("model_versions")
    op.drop_index("ix_devices_device_id", table_name="devices")
    op.drop_table("devices")
