"""
Server Configuration Module

Centralized configuration management using environment variables with sensible defaults.
All configuration is loaded once at startup and validated.
"""

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings

# Configure logging format
LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s:%(lineno)d | %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables.

    All settings have sensible defaults for development.
    In production, override via .env file or environment variables.
    """

    # Application
    app_name: str = "Flood Detection Server"
    app_version: str = "0.1.0"
    debug: bool = Field(default=True, description="Enable debug mode")
    log_level: str = Field(default="INFO", description="Logging level")

    # Server
    host: str = Field(default="0.0.0.0", description="Server host")
    port: int = Field(default=8000, description="Server port")

    # Database
    duckdb_path: Path = Field(
        default=Path("./data/flood.duckdb"),
        description="Path to DuckDB database file"
    )

    # Sentinel Hub API
    sentinel_hub_client_id: Optional[str] = Field(
        default=None,
        description="Sentinel Hub OAuth client ID"
    )
    sentinel_hub_client_secret: Optional[str] = Field(
        default=None,
        description="Sentinel Hub OAuth client secret"
    )

    # Gemini AI
    gemini_api_key: Optional[str] = Field(
        default=None,
        description="Google AI Studio API key for Gemini"
    )
    gemini_model: str = Field(
        default="gemini-2.0-flash-exp",
        description="Gemini model to use"
    )

    # WebSocket
    ws_max_connections: int = Field(
        default=100,
        description="Maximum WebSocket connections"
    )
    ws_heartbeat_interval: int = Field(
        default=30,
        description="WebSocket heartbeat interval in seconds"
    )

    # Simulation
    simulation_default_interval: int = Field(
        default=10,
        description="Default simulation tick interval in seconds"
    )
    simulation_max_ticks: int = Field(
        default=100,
        description="Maximum simulation ticks before auto-stop"
    )

    # NYC Default Location
    nyc_bbox: list[float] = Field(
        default=[-74.02, 40.70, -73.97, 40.75],
        description="Default bounding box [min_lon, min_lat, max_lon, max_lat]"
    )

    # SSL (for corporate networks)
    ssl_cert_path: Optional[Path] = Field(
        default=None,
        description="Path to SSL certificate bundle"
    )

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"  # Ignore extra env vars

    @property
    def ssl_verify(self) -> bool | str:
        """Return SSL verification setting for requests."""
        if self.ssl_cert_path and self.ssl_cert_path.exists():
            return str(self.ssl_cert_path)
        return True

    def has_sentinel_credentials(self) -> bool:
        """Check if Sentinel Hub credentials are configured."""
        return bool(self.sentinel_hub_client_id and self.sentinel_hub_client_secret)

    def has_gemini_key(self) -> bool:
        """Check if Gemini API key is configured."""
        return bool(self.gemini_api_key)


@lru_cache()
def get_settings() -> Settings:
    """
    Get cached settings instance.

    Settings are loaded once and cached for the lifetime of the application.
    This ensures consistent configuration across all modules.

    Returns:
        Settings: Application settings instance
    """
    return Settings()


def setup_logging(level: Optional[str] = None) -> logging.Logger:
    """
    Configure application-wide logging.

    Args:
        level: Override log level (default: from settings)

    Returns:
        Logger: Root logger instance
    """
    settings = get_settings()
    log_level = level or settings.log_level

    logging.basicConfig(
        level=getattr(logging, log_level.upper()),
        format=LOG_FORMAT,
        datefmt=LOG_DATE_FORMAT,
    )

    # Reduce noise from third-party libraries
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("gradio_client").setLevel(logging.WARNING)

    logger = logging.getLogger("flood")
    logger.info(f"Logging configured at {log_level} level")

    return logger


# Create module-level logger
logger = logging.getLogger("flood")
