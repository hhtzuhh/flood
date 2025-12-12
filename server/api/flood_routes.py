"""
Flood Detection Routes

API endpoints for flood detection operations:
- Trigger new flood detection
- Get detection results
- Get flood mask as GeoJSON
"""

import logging
from datetime import datetime
from typing import Any, Optional
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel, Field

from server.config import get_settings
from server.database import get_db
from server.services import get_flood_detection_service

logger = logging.getLogger("flood.api.flood")
router = APIRouter()


# =============================================================================
# Background Task
# =============================================================================

async def run_detection_pipeline(detection_id: str, bbox: list[float], days_back: int) -> None:
    """
    Background task to run the full flood detection pipeline.

    This runs asynchronously after the API returns, allowing the client
    to poll for status updates.

    Args:
        detection_id: UUID of the detection record
        bbox: Bounding box [min_lon, min_lat, max_lon, max_lat]
        days_back: Days to search for imagery
    """
    logger.info(f"Background task started for detection {detection_id}")
    try:
        service = get_flood_detection_service()
        await service.detect(detection_id, bbox, days_back)
        logger.info(f"Background task completed for detection {detection_id}")
    except Exception as e:
        logger.error(f"Background task failed for detection {detection_id}: {e}")
        # Status already updated to 'failed' by the service


# =============================================================================
# Request/Response Models
# =============================================================================

class FloodDetectionRequest(BaseModel):
    """Request to trigger a new flood detection."""

    bbox: list[float] = Field(
        default=None,
        description="Bounding box [min_lon, min_lat, max_lon, max_lat]. Defaults to NYC.",
        min_length=4,
        max_length=4,
    )
    days_back: int = Field(
        default=30,
        description="Number of days to search for imagery",
        ge=1,
        le=90,
    )

    def get_bbox(self) -> list[float]:
        """Get bbox with default fallback."""
        return self.bbox or get_settings().nyc_bbox


class FloodDetectionResponse(BaseModel):
    """Response after triggering flood detection."""

    detection_id: str
    status: str
    message: str
    bbox: list[float]


class FloodDetectionResult(BaseModel):
    """Complete flood detection result."""

    id: str
    detection_timestamp: datetime
    bbox: list[float]
    flood_area_sqkm: Optional[float]
    flood_coverage_pct: Optional[float]
    status: str
    source_imagery_path: Optional[str]
    affected_buildings_count: Optional[int] = 0
    total_estimated_damage: Optional[float] = 0


# =============================================================================
# Endpoints
# =============================================================================

@router.post("/detect", response_model=FloodDetectionResponse)
async def trigger_detection(
    request: FloodDetectionRequest,
    background_tasks: BackgroundTasks,
) -> FloodDetectionResponse:
    """
    Trigger a new flood detection pipeline.

    This endpoint:
    1. Creates a new detection record in the database
    2. Queues the detection pipeline for background execution
    3. Returns immediately with a detection ID for tracking

    Args:
        request: Detection parameters (bbox, days_back)
        background_tasks: FastAPI background task handler

    Returns:
        Detection ID and status for tracking progress
    """
    settings = get_settings()

    # Validate Sentinel Hub credentials
    if not settings.has_sentinel_credentials():
        raise HTTPException(
            status_code=503,
            detail="Sentinel Hub credentials not configured. Set SENTINEL_HUB_CLIENT_ID and SENTINEL_HUB_CLIENT_SECRET in .env",
        )

    bbox = request.get_bbox()
    detection_id = str(uuid4())

    logger.info(f"Creating flood detection {detection_id} for bbox {bbox}")

    # Insert detection record
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO flood_detections (id, bbox_min_lon, bbox_min_lat, bbox_max_lon, bbox_max_lat, status)
            VALUES (?, ?, ?, ?, ?, 'pending')
            """,
            [detection_id, bbox[0], bbox[1], bbox[2], bbox[3]],
        )

    # Queue background detection - runs Sentinel Hub → Prithvi → DuckDB pipeline
    background_tasks.add_task(run_detection_pipeline, detection_id, bbox, request.days_back)

    return FloodDetectionResponse(
        detection_id=detection_id,
        status="pending",
        message="Detection queued for processing. Poll /api/flood/detections/{id} for status.",
        bbox=bbox,
    )


@router.get("/detections")
async def list_detections(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status: Optional[str] = Query(default=None, description="Filter by status"),
) -> dict[str, Any]:
    """
    List flood detections with pagination.

    Args:
        limit: Maximum number of results (1-100)
        offset: Number of results to skip
        status: Optional status filter (pending, processing, completed, failed)

    Returns:
        Paginated list of flood detections
    """
    with get_db() as conn:
        # Build query
        query = """
            SELECT
                id,
                detection_timestamp,
                bbox_min_lon,
                bbox_min_lat,
                bbox_max_lon,
                bbox_max_lat,
                flood_area_sqkm,
                flood_coverage_pct,
                status,
                source_imagery_path,
                created_at
            FROM flood_detections
        """
        params: list[Any] = []

        if status:
            query += " WHERE status = ?"
            params.append(status)

        query += " ORDER BY detection_timestamp DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        results = conn.execute(query, params).fetchall()

        # Count total
        count_query = "SELECT COUNT(*) FROM flood_detections"
        if status:
            count_query += " WHERE status = ?"
            total = conn.execute(count_query, [status]).fetchone()[0]
        else:
            total = conn.execute(count_query).fetchone()[0]

    detections = [
        {
            "id": row[0],
            "detection_timestamp": row[1].isoformat() if row[1] else None,
            "bbox": [row[2], row[3], row[4], row[5]],
            "flood_area_sqkm": row[6],
            "flood_coverage_pct": row[7],
            "status": row[8],
            "source_imagery_path": row[9],
            "created_at": row[10].isoformat() if row[10] else None,
        }
        for row in results
    ]

    return {
        "detections": detections,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/detections/{detection_id}")
async def get_detection(detection_id: str) -> dict[str, Any]:
    """
    Get detailed information about a specific flood detection.

    Args:
        detection_id: UUID of the detection

    Returns:
        Complete detection details including buildings and agent decisions
    """
    with get_db() as conn:
        # Get detection
        result = conn.execute(
            """
            SELECT
                id, detection_timestamp, bbox_min_lon, bbox_min_lat,
                bbox_max_lon, bbox_max_lat, flood_mask_geojson,
                flood_area_sqkm, flood_coverage_pct, source_imagery_path,
                source_date, status, error_message, created_at, updated_at
            FROM flood_detections
            WHERE id = ?
            """,
            [detection_id],
        ).fetchone()

        if not result:
            raise HTTPException(status_code=404, detail=f"Detection {detection_id} not found")

        # Get affected buildings count
        buildings_count = conn.execute(
            "SELECT COUNT(*) FROM affected_buildings WHERE detection_id = ?",
            [detection_id],
        ).fetchone()[0]

        # Get damage estimate
        damage_sum = conn.execute(
            "SELECT COALESCE(SUM(estimated_damage_usd), 0) FROM affected_buildings WHERE detection_id = ?",
            [detection_id],
        ).fetchone()[0]

    return {
        "id": result[0],
        "detection_timestamp": result[1].isoformat() if result[1] else None,
        "bbox": [result[2], result[3], result[4], result[5]],
        "flood_mask_geojson": result[6],
        "flood_area_sqkm": result[7],
        "flood_coverage_pct": result[8],
        "source_imagery_path": result[9],
        "source_date": result[10].isoformat() if result[10] else None,
        "status": result[11],
        "error_message": result[12],
        "created_at": result[13].isoformat() if result[13] else None,
        "updated_at": result[14].isoformat() if result[14] else None,
        "affected_buildings_count": buildings_count,
        "total_estimated_damage_usd": damage_sum,
    }


@router.get("/detections/{detection_id}/geojson")
async def get_flood_geojson(detection_id: str) -> dict[str, Any]:
    """
    Get flood mask as GeoJSON for map overlay.

    Args:
        detection_id: UUID of the detection

    Returns:
        GeoJSON FeatureCollection of flood areas
    """
    import json

    with get_db() as conn:
        result = conn.execute(
            "SELECT flood_mask_geojson, status FROM flood_detections WHERE id = ?",
            [detection_id],
        ).fetchone()

        if not result:
            raise HTTPException(status_code=404, detail=f"Detection {detection_id} not found")

        geojson_str, status = result

        if status != "completed":
            raise HTTPException(
                status_code=400,
                detail=f"Detection not completed. Current status: {status}",
            )

        if not geojson_str:
            # Return empty feature collection if no flood mask
            return {
                "type": "FeatureCollection",
                "features": [],
                "properties": {
                    "detection_id": detection_id,
                    "status": status,
                },
            }

        try:
            geojson = json.loads(geojson_str)
            geojson["properties"] = geojson.get("properties", {})
            geojson["properties"]["detection_id"] = detection_id
            return geojson
        except json.JSONDecodeError:
            logger.error(f"Invalid GeoJSON for detection {detection_id}")
            raise HTTPException(status_code=500, detail="Invalid GeoJSON data")


class TimeSeriesRequest(BaseModel):
    """Request for time-series flood detection."""

    bbox: list[float] = Field(
        default=None,
        description="Bounding box [min_lon, min_lat, max_lon, max_lat]. Defaults to NYC.",
        min_length=4,
        max_length=4,
    )
    start_date: str = Field(
        description="Start date for imagery search (YYYY-MM-DD)",
        examples=["2021-09-01"],
    )
    end_date: str = Field(
        description="End date for imagery search (YYYY-MM-DD)",
        examples=["2021-09-05"],
    )
    num_images: int = Field(
        default=5,
        description="Number of images to generate",
        ge=2,
        le=10,
    )
    time_window_hours: int = Field(
        default=1,
        description="Time window between generated images (hours)",
        ge=1,
        le=24,
    )

    def get_bbox(self) -> list[float]:
        """Get bbox with default fallback."""
        return self.bbox or get_settings().nyc_bbox


async def run_timeseries_pipeline(
    series_id: str,
    bbox: list[float],
    start_date: str,
    end_date: str,
    num_images: int,
    time_window_hours: int,
) -> None:
    """Background task to run time-series detection."""
    import json

    logger.info(f"Time-series task started: {series_id}")

    try:
        # Update status to processing
        with get_db() as conn:
            conn.execute(
                "UPDATE time_series SET status = 'processing' WHERE id = ?",
                [series_id],
            )

        # Run pipeline using integrated service
        service = get_flood_detection_service()
        results = await service.detect_timeseries(
            series_id=series_id,
            bbox=bbox,
            start_date=start_date,
            end_date=end_date,
            num_images=num_images,
            time_window_hours=time_window_hours,
        )

        # Save results
        with get_db() as conn:
            conn.execute(
                """
                UPDATE time_series
                SET status = 'completed', results = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                [json.dumps(results), series_id],
            )

        logger.info(f"Time-series task completed: {series_id}")

    except Exception as e:
        logger.error(f"Time-series task failed: {series_id}: {e}")
        with get_db() as conn:
            conn.execute(
                "UPDATE time_series SET status = 'failed', error_message = ? WHERE id = ?",
                [str(e), series_id],
            )


@router.post("/timeseries")
async def trigger_timeseries(
    request: TimeSeriesRequest,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    """
    Fetch multiple Sentinel-2 images as a time series.

    This endpoint:
    1. Searches for available satellite passes within date range
    2. Fetches imagery and runs Prithvi segmentation for each
    3. Generates N images with configurable time window between them

    Example: Hurricane Ida analysis
    ```
    POST /api/flood/timeseries
    {
        "start_date": "2021-09-01",
        "end_date": "2021-09-05",
        "num_images": 5,
        "time_window_hours": 1
    }
    ```

    Returns 5 images labeled as T+0h, T+1h, T+2h, T+3h, T+4h

    Args:
        request: Time series parameters

    Returns:
        Series ID for tracking progress
    """
    settings = get_settings()

    if not settings.has_sentinel_credentials():
        raise HTTPException(
            status_code=503,
            detail="Sentinel Hub credentials not configured",
        )

    bbox = request.get_bbox()
    series_id = str(uuid4())

    logger.info(f"Creating time-series {series_id}: {request.num_images} images from {request.start_date} to {request.end_date}")

    # Create time_series table if not exists
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS time_series (
                id VARCHAR PRIMARY KEY,
                bbox_min_lon DOUBLE,
                bbox_min_lat DOUBLE,
                bbox_max_lon DOUBLE,
                bbox_max_lat DOUBLE,
                start_date VARCHAR,
                end_date VARCHAR,
                num_images INTEGER,
                time_window_hours INTEGER,
                status VARCHAR DEFAULT 'pending',
                results JSON,
                error_message VARCHAR,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute(
            """
            INSERT INTO time_series (id, bbox_min_lon, bbox_min_lat, bbox_max_lon, bbox_max_lat,
                                     start_date, end_date, num_images, time_window_hours, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
            """,
            [series_id, bbox[0], bbox[1], bbox[2], bbox[3],
             request.start_date, request.end_date, request.num_images, request.time_window_hours],
        )

    # Queue background task
    background_tasks.add_task(
        run_timeseries_pipeline,
        series_id,
        bbox,
        request.start_date,
        request.end_date,
        request.num_images,
        request.time_window_hours,
    )

    return {
        "series_id": series_id,
        "status": "pending",
        "message": f"Fetching {request.num_images} images from {request.start_date} to {request.end_date}. Poll /api/flood/timeseries/{series_id} for status.",
        "bbox": bbox,
        "start_date": request.start_date,
        "end_date": request.end_date,
        "num_images": request.num_images,
        "time_window_hours": request.time_window_hours,
    }


@router.get("/timeseries/{series_id}")
async def get_timeseries(series_id: str) -> dict[str, Any]:
    """
    Get time-series detection status and results.

    Returns list of images with:
    - real_date: Actual satellite capture date
    - generated_timestamp: Generated timestamp based on time_window_hours
    - label: Human readable label (T+0h, T+1h, etc.)
    - flood_mask_path: Path to Prithvi segmentation output
    """
    import json

    with get_db() as conn:
        result = conn.execute(
            """
            SELECT id, status, results, error_message, created_at, updated_at,
                   num_images, time_window_hours, start_date, end_date
            FROM time_series WHERE id = ?
            """,
            [series_id],
        ).fetchone()

        if not result:
            raise HTTPException(status_code=404, detail=f"Time series {series_id} not found")

    results = None
    if result[2]:
        try:
            results = json.loads(result[2])
        except json.JSONDecodeError:
            pass

    return {
        "series_id": result[0],
        "status": result[1],
        "images": results or [],
        "error_message": result[3],
        "created_at": result[4].isoformat() if result[4] else None,
        "updated_at": result[5].isoformat() if result[5] else None,
        "num_images": result[6],
        "time_window_hours": result[7],
        "start_date": result[8],
        "end_date": result[9],
    }


@router.get("/latest")
async def get_latest_detection() -> dict[str, Any]:
    """
    Get the most recent completed flood detection.

    Returns:
        Latest completed detection with summary stats
    """
    with get_db() as conn:
        result = conn.execute(
            """
            SELECT
                fd.id,
                fd.detection_timestamp,
                fd.bbox_min_lon,
                fd.bbox_min_lat,
                fd.bbox_max_lon,
                fd.bbox_max_lat,
                fd.flood_area_sqkm,
                fd.flood_coverage_pct,
                fd.flood_mask_geojson,
                fd.status,
                COUNT(ab.id) as buildings_count,
                COALESCE(SUM(ab.estimated_damage_usd), 0) as total_damage
            FROM flood_detections fd
            LEFT JOIN affected_buildings ab ON fd.id = ab.detection_id
            WHERE fd.status = 'completed'
            GROUP BY fd.id
            ORDER BY fd.detection_timestamp DESC
            LIMIT 1
            """,
        ).fetchone()

        if not result:
            raise HTTPException(
                status_code=404,
                detail="No completed flood detections found",
            )

    import json

    flood_geojson = None
    if result[8]:
        try:
            flood_geojson = json.loads(result[8])
        except json.JSONDecodeError:
            pass

    return {
        "id": result[0],
        "detection_timestamp": result[1].isoformat() if result[1] else None,
        "bbox": [result[2], result[3], result[4], result[5]],
        "flood_area_sqkm": result[6],
        "flood_coverage_pct": result[7],
        "flood_mask_geojson": flood_geojson,
        "status": result[9],
        "affected_buildings_count": result[10],
        "total_estimated_damage_usd": result[11],
    }
