"""Version 1 API router aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from backend.app.api.v1 import analytics, anomalies, devices, health, ml, readings

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(readings.router)
api_v1_router.include_router(analytics.router)
api_v1_router.include_router(anomalies.router)
api_v1_router.include_router(devices.router)
api_v1_router.include_router(ml.router)
