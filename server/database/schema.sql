-- =============================================================================
-- Flood Detection System - DuckDB Schema
-- =============================================================================
-- This schema supports the real-time flood detection and response system.
-- Uses DuckDB spatial extension for geospatial queries.
-- =============================================================================

-- Install and load spatial extension (idempotent)
INSTALL spatial;
LOAD spatial;

-- =============================================================================
-- TABLE: flood_detections
-- Stores flood detection results from satellite imagery analysis
-- =============================================================================
CREATE TABLE IF NOT EXISTS flood_detections (
    id VARCHAR PRIMARY KEY DEFAULT (uuid()::VARCHAR),
    detection_timestamp TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Bounding box coordinates [min_lon, min_lat, max_lon, max_lat]
    bbox_min_lon DOUBLE NOT NULL,
    bbox_min_lat DOUBLE NOT NULL,
    bbox_max_lon DOUBLE NOT NULL,
    bbox_max_lat DOUBLE NOT NULL,

    -- Flood mask as GeoJSON FeatureCollection
    flood_mask_geojson TEXT,
    flood_area_sqkm DOUBLE,
    flood_coverage_pct DOUBLE,

    -- Source imagery information
    source_imagery_path TEXT,
    source_date DATE,
    cloud_coverage_pct DOUBLE,

    -- Processing status: pending, processing, completed, failed
    status VARCHAR(20) DEFAULT 'pending',
    error_message TEXT,

    -- Audit timestamps
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- =============================================================================
-- TABLE: flood_deltas
-- Stores incremental flood changes (for real-time simulation)
-- Each delta represents a 10-second tick in the simulation
-- =============================================================================
CREATE TABLE IF NOT EXISTS flood_deltas (
    id VARCHAR PRIMARY KEY DEFAULT (uuid()::VARCHAR),
    detection_id VARCHAR REFERENCES flood_detections(id),
    delta_timestamp TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Delta type: expansion, contraction, new_area, cleared
    delta_type VARCHAR(20) NOT NULL,

    -- Changed geometry as GeoJSON
    delta_geojson TEXT,
    area_change_sqkm DOUBLE,  -- Positive = expansion, Negative = contraction
    cumulative_area_sqkm DOUBLE,

    -- Simulation metadata
    is_simulated BOOLEAN DEFAULT TRUE,
    simulation_scenario VARCHAR(50),  -- rising_water, flash_flood, receding, tidal
    tick_number INTEGER NOT NULL
);

-- =============================================================================
-- TABLE: affected_buildings
-- Buildings impacted by flood detections (from USA Structures API)
-- =============================================================================
CREATE TABLE IF NOT EXISTS affected_buildings (
    id VARCHAR PRIMARY KEY DEFAULT (uuid()::VARCHAR),
    detection_id VARCHAR REFERENCES flood_detections(id),

    -- Building identification from FEMA USA Structures
    build_id VARCHAR(50),
    property_address TEXT,
    property_city VARCHAR(100),
    property_state VARCHAR(10),
    square_feet DOUBLE,
    latitude DOUBLE,
    longitude DOUBLE,

    -- Building footprint as GeoJSON Polygon
    footprint_geojson TEXT,

    -- Impact assessment
    flood_depth_estimate_ft DOUBLE,
    impact_level VARCHAR(20),  -- minor, moderate, severe, critical
    estimated_damage_usd DOUBLE,

    -- Tracking
    first_detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- =============================================================================
-- TABLE: agent_decisions
-- AI agent recommendations and evacuation plans
-- =============================================================================
CREATE TABLE IF NOT EXISTS agent_decisions (
    id VARCHAR PRIMARY KEY DEFAULT (uuid()::VARCHAR),
    detection_id VARCHAR REFERENCES flood_detections(id),

    -- Agent identification
    agent_type VARCHAR(50) NOT NULL,  -- situation_analysis, evacuation_planner, rescue_coordinator, damage_assessor
    agent_model VARCHAR(50) DEFAULT 'gemini-2.0-flash-exp',

    -- Input context (JSON with flood data, buildings, etc.)
    input_context_json TEXT,

    -- Agent output
    recommendation TEXT,
    priority_level VARCHAR(20),  -- low, medium, high, critical
    confidence_score DOUBLE,

    -- Structured outputs (JSON)
    affected_areas_json TEXT,
    evacuation_routes_json TEXT,
    resource_needs_json TEXT,

    -- Timestamps
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    processed_at TIMESTAMP,
    acknowledged_at TIMESTAMP
);

-- =============================================================================
-- TABLE: chat_history
-- Conversation history with Gemini AI agent
-- =============================================================================
CREATE TABLE IF NOT EXISTS chat_history (
    id VARCHAR PRIMARY KEY DEFAULT (uuid()::VARCHAR),
    detection_id VARCHAR,
    session_id VARCHAR NOT NULL,

    -- Message content
    role VARCHAR(20) NOT NULL,  -- user, assistant, system
    content TEXT NOT NULL,

    -- Metadata (optional JSON for tool calls, etc.)
    metadata_json TEXT,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- =============================================================================
-- TABLE: websocket_sessions
-- Active WebSocket connection tracking
-- =============================================================================
CREATE TABLE IF NOT EXISTS websocket_sessions (
    session_id VARCHAR PRIMARY KEY,
    connected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_ping_at TIMESTAMP,
    client_info TEXT,  -- JSON with user agent, IP, etc.
    subscribed_regions TEXT  -- JSON array of subscribed bbox regions
);

-- =============================================================================
-- INDEXES
-- Optimize common query patterns
-- =============================================================================

-- Flood detections by timestamp (most recent first)
CREATE INDEX IF NOT EXISTS idx_flood_detections_timestamp
ON flood_detections (detection_timestamp DESC);

-- Flood detections by status
CREATE INDEX IF NOT EXISTS idx_flood_detections_status
ON flood_detections (status);

-- Flood deltas by detection
CREATE INDEX IF NOT EXISTS idx_flood_deltas_detection
ON flood_deltas (detection_id, tick_number);

-- Affected buildings by detection
CREATE INDEX IF NOT EXISTS idx_affected_buildings_detection
ON affected_buildings (detection_id);

-- Affected buildings by impact level
CREATE INDEX IF NOT EXISTS idx_affected_buildings_impact
ON affected_buildings (detection_id, impact_level);

-- Agent decisions by detection and type
CREATE INDEX IF NOT EXISTS idx_agent_decisions_detection
ON agent_decisions (detection_id, agent_type);

-- Chat history by session
CREATE INDEX IF NOT EXISTS idx_chat_history_session
ON chat_history (session_id, created_at);

-- =============================================================================
-- VIEWS
-- Common query patterns as reusable views
-- =============================================================================

-- Latest flood status with impact summary
CREATE OR REPLACE VIEW v_latest_flood_status AS
SELECT
    fd.id,
    fd.detection_timestamp,
    fd.bbox_min_lon,
    fd.bbox_min_lat,
    fd.bbox_max_lon,
    fd.bbox_max_lat,
    fd.flood_area_sqkm,
    fd.flood_coverage_pct,
    fd.status,
    COUNT(DISTINCT ab.id) as affected_buildings_count,
    SUM(ab.estimated_damage_usd) as total_estimated_damage,
    COUNT(DISTINCT CASE WHEN ab.impact_level = 'critical' THEN ab.id END) as critical_buildings,
    COUNT(DISTINCT CASE WHEN ab.impact_level = 'severe' THEN ab.id END) as severe_buildings
FROM flood_detections fd
LEFT JOIN affected_buildings ab ON fd.id = ab.detection_id
WHERE fd.status = 'completed'
GROUP BY fd.id, fd.detection_timestamp, fd.bbox_min_lon, fd.bbox_min_lat,
         fd.bbox_max_lon, fd.bbox_max_lat, fd.flood_area_sqkm,
         fd.flood_coverage_pct, fd.status
ORDER BY fd.detection_timestamp DESC
LIMIT 10;

-- Building impact summary by detection
CREATE OR REPLACE VIEW v_building_impact_summary AS
SELECT
    detection_id,
    impact_level,
    COUNT(*) as building_count,
    SUM(square_feet) as total_sqft,
    SUM(estimated_damage_usd) as total_damage_usd,
    AVG(flood_depth_estimate_ft) as avg_flood_depth_ft
FROM affected_buildings
GROUP BY detection_id, impact_level;
