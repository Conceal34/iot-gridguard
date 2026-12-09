"""API key authentication helpers for protected endpoints."""

from __future__ import annotations

import secrets

from fastapi import Depends, Header, HTTPException, status

from backend.app.core.config import Settings, get_settings


def verify_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> None:
    """Validate `X-API-Key` header when an API key is configured or strictly required."""
    expected = settings.gridguard_api_key.strip()
    if not expected:
        if settings.require_api_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Server API key enforcement is enabled but GRIDGUARD_API_KEY is unset.",
            )
        return

    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header.",
        )


def verify_read_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> None:
    """Optionally enforce `X-API-Key` on read endpoints when `REQUIRE_API_KEY_FOR_READS=true`."""
    if not settings.require_api_key_for_reads:
        return
    verify_api_key(x_api_key=x_api_key, settings=settings)
