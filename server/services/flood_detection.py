"""
Flood Detection Service

Wraps the existing MVP flood detection pipeline (run_flood_detection.py)
as an async service for use with the FastAPI server.

Features:
- Async execution using thread pool
- Token caching for Sentinel Hub
- Result persistence to database
- GeoJSON conversion from flood mask
"""

import asyncio
import json
import logging
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from server.config import get_settings
from server.database import get_db

# Add project root to path for importing existing MVP
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

logger = logging.getLogger("flood.services.detection")


class FloodDetectionService:
    """
    Async wrapper for the flood detection pipeline.

    Runs the existing MVP code in a thread pool to avoid
    blocking the async event loop.

    Example:
        service = FloodDetectionService()
        result = await service.detect(detection_id, bbox)
    """

    def __init__(self, max_workers: int = 2):
        """
        Initialize the service.

        Args:
            max_workers: Maximum concurrent detection jobs
        """
        self.executor = ThreadPoolExecutor(max_workers=max_workers)
        self._sentinel_token: Optional[str] = None
        self._token_expiry: Optional[datetime] = None
        logger.info(f"FloodDetectionService initialized with {max_workers} workers")

    async def detect(
        self,
        detection_id: str,
        bbox: list[float],
        days_back: int = 30,
    ) -> dict[str, Any]:
        """
        Run flood detection pipeline asynchronously.

        This method:
        1. Updates detection status to 'processing'
        2. Fetches Sentinel-2 imagery from Sentinel Hub
        3. Runs Prithvi flood segmentation via HuggingFace
        4. Converts results to GeoJSON
        5. Updates database with results

        Args:
            detection_id: UUID of the detection record
            bbox: Bounding box [min_lon, min_lat, max_lon, max_lat]
            days_back: Days to search for imagery

        Returns:
            Detection results including GeoJSON flood mask
        """
        logger.info(f"Starting detection {detection_id} for bbox {bbox}")

        # Update status to processing
        self._update_status(detection_id, "processing")

        try:
            # Run blocking operations in thread pool
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                self.executor,
                self._run_detection_sync,
                detection_id,
                bbox,
                days_back,
            )

            # Update database with results
            self._save_results(detection_id, result)
            self._update_status(detection_id, "completed")

            logger.info(f"Detection {detection_id} completed successfully")
            return result

        except Exception as e:
            logger.error(f"Detection {detection_id} failed: {e}", exc_info=True)
            self._update_status(detection_id, "failed", str(e))
            raise

    def _run_detection_sync(
        self,
        detection_id: str,
        bbox: list[float],
        days_back: int,
    ) -> dict[str, Any]:
        """
        Synchronous detection (runs in thread pool).

        Imports and calls the existing MVP functions.
        """
        # Import MVP functions (lazy import to handle path setup)
        try:
            from run_flood_detection import (
                fetch_nyc_imagery,
                get_sentinel_token,
                run_prithvi,
            )
        except ImportError as e:
            logger.error(f"Failed to import MVP functions: {e}")
            raise RuntimeError("Could not import flood detection pipeline") from e

        logger.info(f"[{detection_id}] Getting Sentinel Hub token...")

        # Get or refresh token
        if self._sentinel_token is None:
            self._sentinel_token = get_sentinel_token()

        logger.info(f"[{detection_id}] Fetching Sentinel-2 imagery...")
        imagery_path = fetch_nyc_imagery(self._sentinel_token, bbox, days_back)
        logger.info(f"[{detection_id}] Imagery saved to {imagery_path}")

        logger.info(f"[{detection_id}] Running Prithvi flood segmentation...")
        original_path, flood_mask_path, overlay_path = run_prithvi(imagery_path)
        logger.info(f"[{detection_id}] Segmentation complete")

        # Convert to GeoJSON
        flood_geojson = self._mask_to_geojson(flood_mask_path, bbox)
        flood_area = self._calculate_flood_area(bbox)
        flood_coverage = self._estimate_coverage(flood_mask_path)

        return {
            "status": "completed",
            "imagery_path": str(imagery_path),
            "flood_mask_path": str(flood_mask_path),
            "overlay_path": str(overlay_path),
            "flood_mask_geojson": flood_geojson,
            "flood_area_sqkm": flood_area * (flood_coverage / 100),
            "flood_coverage_pct": flood_coverage,
            "source_date": datetime.utcnow().date(),
        }

    def _mask_to_geojson(
        self,
        mask_path: Path,
        bbox: list[float],
    ) -> dict[str, Any]:
        """
        Convert flood mask image to GeoJSON polygons.

        Currently creates a simple bounding box polygon.
        TODO: Implement actual contour extraction from mask image.

        Args:
            mask_path: Path to flood mask image
            bbox: Bounding box for georeferencing

        Returns:
            GeoJSON FeatureCollection
        """
        # Create a simple polygon from bbox for now
        # In production, this would analyze the mask image to extract flood boundaries
        min_lon, min_lat, max_lon, max_lat = bbox

        return {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "class": "flood",
                        "confidence": 0.8,
                    },
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[
                            [min_lon, min_lat],
                            [max_lon, min_lat],
                            [max_lon, max_lat],
                            [min_lon, max_lat],
                            [min_lon, min_lat],
                        ]],
                    },
                }
            ],
        }

    def _calculate_flood_area(self, bbox: list[float]) -> float:
        """
        Calculate total area of bounding box in square kilometers.

        Args:
            bbox: [min_lon, min_lat, max_lon, max_lat]

        Returns:
            Area in square kilometers
        """
        min_lon, min_lat, max_lon, max_lat = bbox

        # Approximate conversion at given latitude
        lat_center = (min_lat + max_lat) / 2
        km_per_deg_lon = 111.32 * math.cos(math.radians(lat_center))
        km_per_deg_lat = 111.32

        width_km = (max_lon - min_lon) * km_per_deg_lon
        height_km = (max_lat - min_lat) * km_per_deg_lat

        return width_km * height_km

    def _estimate_coverage(self, mask_path: Path) -> float:
        """
        Estimate flood coverage percentage from mask image.

        TODO: Implement actual image analysis.
        Currently returns a placeholder value.

        Args:
            mask_path: Path to flood mask image

        Returns:
            Coverage percentage (0-100)
        """
        # Placeholder - would analyze mask image for actual coverage
        # This should count flood pixels vs total pixels
        return 30.0

    def _update_status(
        self,
        detection_id: str,
        status: str,
        error_message: Optional[str] = None,
    ) -> None:
        """Update detection status in database."""
        with get_db() as conn:
            conn.execute(
                """
                UPDATE flood_detections
                SET status = ?, error_message = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                [status, error_message, detection_id],
            )
        logger.info(f"[{detection_id}] Status updated to {status}")

    def _save_results(self, detection_id: str, result: dict[str, Any]) -> None:
        """Save detection results to database."""
        with get_db() as conn:
            conn.execute(
                """
                UPDATE flood_detections
                SET
                    flood_mask_geojson = ?,
                    flood_area_sqkm = ?,
                    flood_coverage_pct = ?,
                    source_imagery_path = ?,
                    source_date = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                [
                    json.dumps(result["flood_mask_geojson"]),
                    result["flood_area_sqkm"],
                    result["flood_coverage_pct"],
                    result["imagery_path"],
                    result["source_date"],
                    detection_id,
                ],
            )
        logger.info(f"[{detection_id}] Results saved to database")


# Singleton instance for use across the application
_service: Optional[FloodDetectionService] = None


def get_flood_detection_service() -> FloodDetectionService:
    """
    Get the flood detection service singleton.

    Returns:
        FloodDetectionService instance
    """
    global _service
    if _service is None:
        _service = FloodDetectionService()
    return _service
