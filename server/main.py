"""
Flood Detection Server - Main Application

FastAPI server for real-time flood detection and response system.

Features:
- REST API for flood detection and building queries
- WebSocket for real-time updates
- DuckDB spatial database integration
- Gemini AI agent chat

Usage:
    uvicorn server.main:app --reload --port 8000
"""

import logging
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from server.config import get_settings, setup_logging
from server.database import init_database

# Initialize logging
setup_logging()
logger = logging.getLogger("flood.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan handler.

    Manages startup and shutdown events:
    - Startup: Initialize database, log configuration
    - Shutdown: Clean up resources
    """
    settings = get_settings()

    # === STARTUP ===
    logger.info("=" * 60)
    logger.info(f"Starting {settings.app_name} v{settings.app_version}")
    logger.info("=" * 60)

    # Initialize database
    try:
        init_database()
        logger.info("Database initialized successfully")
    except Exception as e:
        logger.error(f"Database initialization failed: {e}")
        raise

    # Log configuration status
    logger.info(f"Debug mode: {settings.debug}")
    logger.info(f"Database: {settings.duckdb_path}")
    logger.info(f"Sentinel Hub: {'configured' if settings.has_sentinel_credentials() else 'NOT configured'}")
    logger.info(f"Gemini AI: {'configured' if settings.has_gemini_key() else 'NOT configured'}")
    logger.info("=" * 60)

    yield  # Server is running

    # === SHUTDOWN ===
    logger.info("Shutting down server...")
    logger.info("Cleanup complete")


# Create FastAPI application
app = FastAPI(
    title="Flood Detection API",
    description="""
    Real-time flood detection and response system.

    ## Features
    - **Flood Detection**: Trigger and monitor flood detection pipelines
    - **Building Impact**: Query affected buildings from USA Structures
    - **AI Agents**: Chat with Gemini for evacuation planning
    - **Real-time Updates**: WebSocket for live flood monitoring
    - **Simulation**: Test with simulated flood data
    """,
    version="0.1.0",
    lifespan=lifespan,
)

# CORS middleware for frontend access
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, specify allowed origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# === EXCEPTION HANDLERS ===

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Global exception handler for unhandled errors.

    Logs the error and returns a clean JSON response.
    """
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "detail": str(exc) if get_settings().debug else "An unexpected error occurred",
        },
    )


# === HEALTH ENDPOINTS ===

@app.get("/", tags=["Health"])
async def root() -> dict[str, str]:
    """
    Root endpoint - basic health check.

    Returns:
        Basic service information
    """
    return {
        "service": "Flood Detection API",
        "status": "running",
        "docs": "/docs",
    }


@app.get("/health", tags=["Health"])
async def health_check() -> dict[str, Any]:
    """
    Detailed health check endpoint.

    Returns:
        Service health status including:
        - Uptime information
        - Database status
        - External service status
    """
    settings = get_settings()

    # Check database connectivity
    db_status = "healthy"
    try:
        from server.database import get_db
        with get_db() as conn:
            conn.execute("SELECT 1")
    except Exception as e:
        db_status = f"unhealthy: {e}"
        logger.warning(f"Database health check failed: {e}")

    return {
        "status": "healthy" if db_status == "healthy" else "degraded",
        "timestamp": datetime.utcnow().isoformat(),
        "version": settings.app_version,
        "components": {
            "database": db_status,
            "sentinel_hub": "configured" if settings.has_sentinel_credentials() else "not_configured",
            "gemini": "configured" if settings.has_gemini_key() else "not_configured",
        },
    }


@app.get("/config", tags=["Health"])
async def get_config() -> dict[str, Any]:
    """
    Get current configuration (non-sensitive values only).

    Returns:
        Current configuration settings
    """
    settings = get_settings()

    return {
        "app_name": settings.app_name,
        "version": settings.app_version,
        "debug": settings.debug,
        "database_path": str(settings.duckdb_path),
        "default_bbox": settings.nyc_bbox,
        "simulation": {
            "default_interval_seconds": settings.simulation_default_interval,
            "max_ticks": settings.simulation_max_ticks,
        },
        "websocket": {
            "max_connections": settings.ws_max_connections,
            "heartbeat_interval": settings.ws_heartbeat_interval,
        },
    }


# === API ROUTES ===
from server.api import router as api_router
app.include_router(api_router, prefix="/api")

# === WEBSOCKET ===
from server.websocket import ws_router
app.include_router(ws_router, tags=["WebSocket"])


def run():
    """Entry point for running the server via CLI."""
    import uvicorn
    settings = get_settings()
    uvicorn.run(
        "server.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
    )


if __name__ == "__main__":
    run()
