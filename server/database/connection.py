"""
DuckDB Database Connection Module

Provides database connection management with spatial extension support.
Uses connection pooling pattern for efficient resource usage.

Features:
- Automatic spatial extension loading
- Connection context manager
- Schema initialization
"""

import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Generator

import duckdb

from server.config import get_settings

logger = logging.getLogger("flood.database")

# Global connection pool (single connection for DuckDB)
_connection: duckdb.DuckDBPyConnection | None = None


def get_connection() -> duckdb.DuckDBPyConnection:
    """
    Get or create the global DuckDB connection.

    DuckDB works best with a single connection per process.
    This function ensures we reuse the same connection.

    Returns:
        DuckDB connection instance
    """
    global _connection

    if _connection is None:
        settings = get_settings()

        # Ensure data directory exists
        db_path = settings.duckdb_path
        db_path.parent.mkdir(parents=True, exist_ok=True)

        logger.info(f"Connecting to DuckDB at {db_path}")

        # Create connection with settings
        _connection = duckdb.connect(str(db_path))

        # Load spatial extension
        try:
            _connection.execute("INSTALL spatial")
            _connection.execute("LOAD spatial")
            logger.info("Spatial extension loaded successfully")
        except Exception as e:
            logger.warning(f"Could not load spatial extension: {e}")

    return _connection


@contextmanager
def get_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """
    Context manager for database operations.

    Provides a connection and handles cleanup on errors.
    Use this for all database operations to ensure proper resource management.

    Example:
        with get_db() as conn:
            result = conn.execute("SELECT * FROM flood_detections").fetchall()

    Yields:
        DuckDB connection
    """
    conn = get_connection()
    try:
        yield conn
    except Exception as e:
        logger.error(f"Database error: {e}")
        raise


def init_database() -> None:
    """
    Initialize the database schema.

    Creates all required tables if they don't exist.
    Safe to call multiple times - uses CREATE TABLE IF NOT EXISTS.
    """
    settings = get_settings()
    logger.info(f"Initializing database at {settings.duckdb_path}")

    with get_db() as conn:
        # Read and execute schema file
        schema_path = Path(__file__).parent / "schema.sql"

        if schema_path.exists():
            logger.info("Executing schema.sql")
            schema_sql = schema_path.read_text()
            conn.execute(schema_sql)
        else:
            logger.warning("schema.sql not found, using inline schema")
            _create_schema_inline(conn)

        # Verify tables exist
        tables = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
        ).fetchall()
        table_names = [t[0] for t in tables]

        logger.info(f"Database tables: {table_names}")


def _create_schema_inline(conn: duckdb.DuckDBPyConnection) -> None:
    """
    Create database schema using inline SQL.

    Fallback when schema.sql file is not available.
    """
    conn.execute("""
        -- Flood detection results
        CREATE TABLE IF NOT EXISTS flood_detections (
            id VARCHAR PRIMARY KEY DEFAULT (uuid()::VARCHAR),
            detection_timestamp TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,

            -- Bounding box
            bbox_min_lon DOUBLE NOT NULL,
            bbox_min_lat DOUBLE NOT NULL,
            bbox_max_lon DOUBLE NOT NULL,
            bbox_max_lat DOUBLE NOT NULL,

            -- Flood data
            flood_mask_geojson TEXT,
            flood_area_sqkm DOUBLE,
            flood_coverage_pct DOUBLE,

            -- Source info
            source_imagery_path TEXT,
            source_date DATE,

            -- Status
            status VARCHAR(20) DEFAULT 'pending',
            error_message TEXT,

            -- Timestamps
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        -- Incremental flood changes (for simulation)
        CREATE TABLE IF NOT EXISTS flood_deltas (
            id VARCHAR PRIMARY KEY DEFAULT (uuid()::VARCHAR),
            detection_id VARCHAR REFERENCES flood_detections(id),
            delta_timestamp TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,

            delta_type VARCHAR(20) NOT NULL,
            delta_geojson TEXT,
            area_change_sqkm DOUBLE,

            is_simulated BOOLEAN DEFAULT TRUE,
            simulation_scenario VARCHAR(50),
            tick_number INTEGER
        )
    """)

    conn.execute("""
        -- Affected buildings from USA Structures
        CREATE TABLE IF NOT EXISTS affected_buildings (
            id VARCHAR PRIMARY KEY DEFAULT (uuid()::VARCHAR),
            detection_id VARCHAR REFERENCES flood_detections(id),

            -- Building info
            build_id VARCHAR(50),
            property_address TEXT,
            property_city VARCHAR(100),
            property_state VARCHAR(10),
            square_feet DOUBLE,
            latitude DOUBLE,
            longitude DOUBLE,

            -- Footprint
            footprint_geojson TEXT,

            -- Impact assessment
            flood_depth_estimate_ft DOUBLE,
            impact_level VARCHAR(20),
            estimated_damage_usd DOUBLE,

            -- Timestamps
            first_detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        -- AI agent decisions and recommendations
        CREATE TABLE IF NOT EXISTS agent_decisions (
            id VARCHAR PRIMARY KEY DEFAULT (uuid()::VARCHAR),
            detection_id VARCHAR REFERENCES flood_detections(id),

            -- Agent info
            agent_type VARCHAR(50) NOT NULL,
            agent_model VARCHAR(50) DEFAULT 'gemini-2.0-flash-exp',

            -- Input/Output
            input_context_json TEXT,
            recommendation TEXT,
            priority_level VARCHAR(20),
            confidence_score DOUBLE,

            -- Structured outputs
            affected_areas_json TEXT,
            evacuation_routes_json TEXT,
            resource_needs_json TEXT,

            -- Timestamps
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            processed_at TIMESTAMP,
            acknowledged_at TIMESTAMP
        )
    """)

    conn.execute("""
        -- Chat history with Gemini agent
        CREATE TABLE IF NOT EXISTS chat_history (
            id VARCHAR PRIMARY KEY DEFAULT (uuid()::VARCHAR),
            detection_id VARCHAR,
            session_id VARCHAR NOT NULL,

            role VARCHAR(20) NOT NULL,
            content TEXT NOT NULL,

            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        -- WebSocket sessions (for tracking connections)
        CREATE TABLE IF NOT EXISTS websocket_sessions (
            session_id VARCHAR PRIMARY KEY,
            connected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_ping_at TIMESTAMP,
            client_info TEXT,
            subscribed_regions TEXT
        )
    """)

    logger.info("Schema created successfully")


def close_database() -> None:
    """
    Close the database connection.

    Call this during application shutdown.
    """
    global _connection

    if _connection is not None:
        logger.info("Closing database connection")
        _connection.close()
        _connection = None
