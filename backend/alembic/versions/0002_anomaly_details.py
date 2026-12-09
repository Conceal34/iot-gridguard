"""Add details_json explainability column to anomaly_events.

Revision ID: 0002_anomaly_details
Revises: 0001_initial_schema
Create Date: 2026-12-07 01:23:30
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_anomaly_details"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("anomaly_events", sa.Column("details_json", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("anomaly_events", "details_json")
