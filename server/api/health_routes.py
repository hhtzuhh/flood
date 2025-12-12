"""
Health Check Routes

Endpoints for monitoring service health and status.
"""

import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter

from server.config import get_settings
from server.database import get_db

logger = logging.getLogger("flood.api.health")
router = APIRouter()


@router.get("/")
async def health_check() -> dict[str, Any]:
    """
    Basic health check.

    Returns:
        Service status
    """
    return {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
    }


@router.get("/detailed")
async def detailed_health() -> dict[str, Any]:
    """
    Detailed health check with component status.

    Returns:
        Detailed health information including:
        - Database connectivity
        - External service configuration
        - Version information
    """
    settings = get_settings()

    # Check database
    db_status = "healthy"
    db_tables: list[str] = []
    try:
        with get_db() as conn:
            conn.execute("SELECT 1")
            tables = conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
            ).fetchall()
            db_tables = [t[0] for t in tables]
    except Exception as e:
        db_status = f"error: {str(e)}"
        logger.error(f"Database health check failed: {e}")

    return {
        "status": "healthy" if db_status == "healthy" else "degraded",
        "timestamp": datetime.utcnow().isoformat(),
        "version": settings.app_version,
        "components": {
            "database": {
                "status": db_status,
                "path": str(settings.duckdb_path),
                "tables": db_tables,
            },
            "sentinel_hub": {
                "status": "configured" if settings.has_sentinel_credentials() else "not_configured",
            },
            "gemini": {
                "status": "configured" if settings.has_gemini_key() else "not_configured",
                "model": settings.gemini_model,
            },
        },
        "settings": {
            "debug": settings.debug,
            "default_bbox": settings.nyc_bbox,
        },
    }
