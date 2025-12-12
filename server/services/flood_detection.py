"""
Flood Detection Service

Integrated service for flood detection using Sentinel Hub imagery
and Prithvi AI segmentation.

Features:
- Sentinel Hub OAuth2 authentication
- Sentinel-2 imagery fetching (single and time-series)
- Prithvi flood segmentation via HuggingFace
- Async execution using thread pool
- Result persistence to database
- GeoJSON conversion from flood mask
"""

import asyncio
import json
import logging
import math
import os
import shutil
import requests
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from gradio_client import Client, handle_file

from server.config import get_settings
from server.database import get_db

logger = logging.getLogger("flood.services.detection")

# Output directory
OUTPUT_DIR = Path("outputs")

# SSL Certificate (for corporate networks with Zscaler)
CERT_PATH = Path("combined_certs.pem")
SSL_VERIFY = str(CERT_PATH) if CERT_PATH.exists() else True

# Sentinel Hub API URLs
SENTINEL_TOKEN_URL = "https://services.sentinel-hub.com/auth/realms/main/protocol/openid-connect/token"
SENTINEL_PROCESS_URL = "https://services.sentinel-hub.com/api/v1/process"
SENTINEL_CATALOG_URL = "https://services.sentinel-hub.com/api/v1/catalog/1.0.0/search"

# Evalscript for 6-band imagery (required by Prithvi)
EVALSCRIPT_6BAND = """
//VERSION=3
function setup() {
  return {
    input: [{
      bands: ["B02", "B03", "B04", "B8A", "B11", "B12"],
      units: "DN"
    }],
    output: {
      bands: 6,
      sampleType: "FLOAT32"
    }
  };
}

function evaluatePixel(sample) {
  return [sample.B02, sample.B03, sample.B04, sample.B8A, sample.B11, sample.B12];
}
"""


class FloodDetectionService:
    """
    Integrated flood detection service.

    Handles the full pipeline:
    - Sentinel Hub authentication
    - Imagery fetching (single or time-series)
    - Prithvi flood segmentation
    - Database persistence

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
        OUTPUT_DIR.mkdir(exist_ok=True)
        logger.info(f"FloodDetectionService initialized with {max_workers} workers")

    # =========================================================================
    # Sentinel Hub Authentication
    # =========================================================================

    def get_sentinel_token(self) -> str:
        """Get OAuth2 access token from Sentinel Hub."""
        settings = get_settings()
        client_id = settings.sentinel_hub_client_id
        client_secret = settings.sentinel_hub_client_secret

        if not client_id or not client_secret:
            raise ValueError(
                "Missing Sentinel Hub credentials. "
                "Set SENTINEL_HUB_CLIENT_ID and SENTINEL_HUB_CLIENT_SECRET in .env"
            )

        response = requests.post(
            SENTINEL_TOKEN_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
            },
            timeout=10,
            verify=SSL_VERIFY,
        )
        response.raise_for_status()

        token = response.json()["access_token"]
        logger.info("Sentinel Hub token obtained")
        return token

    def _ensure_token(self) -> str:
        """Get or refresh Sentinel Hub token."""
        if self._sentinel_token is None:
            self._sentinel_token = self.get_sentinel_token()
        return self._sentinel_token

    # =========================================================================
    # Sentinel Hub Imagery Fetching
    # =========================================================================

    def fetch_imagery(
        self,
        bbox: list[float],
        days_back: int = 30,
        output_suffix: str = "",
    ) -> Path:
        """
        Fetch Sentinel-2 6-band imagery.

        Args:
            bbox: Bounding box [min_lon, min_lat, max_lon, max_lat]
            days_back: Days to search back for imagery
            output_suffix: Optional suffix for output filename

        Returns:
            Path to downloaded GeoTIFF file
        """
        token = self._ensure_token()

        end_date = datetime.utcnow()
        start_date = end_date - timedelta(days=days_back)
        time_from = start_date.strftime("%Y-%m-%dT00:00:00Z")
        time_to = end_date.strftime("%Y-%m-%dT23:59:59Z")

        logger.info(f"Fetching imagery for bbox {bbox}, {start_date.date()} to {end_date.date()}")

        payload = {
            "input": {
                "bounds": {
                    "bbox": bbox,
                    "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"},
                },
                "data": [
                    {
                        "type": "sentinel-2-l1c",
                        "dataFilter": {
                            "timeRange": {"from": time_from, "to": time_to},
                            "maxCloudCoverage": 30,
                        },
                    }
                ],
            },
            "output": {
                "width": 512,
                "height": 512,
                "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}],
            },
            "evalscript": EVALSCRIPT_6BAND,
        }

        response = requests.post(
            SENTINEL_PROCESS_URL,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=60,
            verify=SSL_VERIFY,
        )
        response.raise_for_status()

        filename = f"nyc_sentinel_{output_suffix}.tif" if output_suffix else "nyc_sentinel.tif"
        output_path = OUTPUT_DIR / filename

        with open(output_path, "wb") as f:
            f.write(response.content)

        file_size = output_path.stat().st_size / 1024
        logger.info(f"Imagery downloaded: {output_path} ({file_size:.1f} KB)")
        return output_path

    def fetch_imagery_for_date(
        self,
        bbox: list[float],
        target_date: str,
        output_suffix: str = "",
    ) -> Path:
        """
        Fetch Sentinel-2 imagery for a specific date.

        Args:
            bbox: Bounding box
            target_date: Date string 'YYYY-MM-DD'
            output_suffix: Suffix for output filename (e.g., "t0")

        Returns:
            Path to downloaded GeoTIFF file
        """
        token = self._ensure_token()

        time_from = f"{target_date}T00:00:00Z"
        time_to = f"{target_date}T23:59:59Z"

        logger.info(f"Fetching imagery for {target_date}")

        payload = {
            "input": {
                "bounds": {
                    "bbox": bbox,
                    "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"},
                },
                "data": [
                    {
                        "type": "sentinel-2-l1c",
                        "dataFilter": {
                            "timeRange": {"from": time_from, "to": time_to},
                            "maxCloudCoverage": 30,
                        },
                    }
                ],
            },
            "output": {
                "width": 512,
                "height": 512,
                "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}],
            },
            "evalscript": EVALSCRIPT_6BAND,
        }

        response = requests.post(
            SENTINEL_PROCESS_URL,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=60,
            verify=SSL_VERIFY,
        )
        response.raise_for_status()

        # Filename format: nyc_sentinel_2021-09-02_t0.tif
        suffix_part = f"_{output_suffix}" if output_suffix else ""
        filename = f"nyc_sentinel_{target_date}{suffix_part}.tif"
        output_path = OUTPUT_DIR / filename

        with open(output_path, "wb") as f:
            f.write(response.content)

        file_size = output_path.stat().st_size / 1024
        logger.info(f"Downloaded: {output_path} ({file_size:.1f} KB)")
        return output_path

    def search_available_dates(
        self,
        bbox: list[float],
        start_date: str,
        end_date: str,
        max_cloud: int = 30,
        limit: int = 5,
    ) -> list[str]:
        """
        Search Sentinel Hub Catalog for available image dates.

        Args:
            bbox: Bounding box
            start_date: Start date 'YYYY-MM-DD'
            end_date: End date 'YYYY-MM-DD'
            max_cloud: Maximum cloud coverage percentage
            limit: Maximum number of dates to return

        Returns:
            List of available dates (most recent first)
        """
        token = self._ensure_token()

        logger.info(f"Searching for images: {start_date} to {end_date}")

        payload = {
            "bbox": bbox,
            "datetime": f"{start_date}T00:00:00Z/{end_date}T23:59:59Z",
            "collections": ["sentinel-2-l1c"],
            "limit": 100,
            "filter": f"eo:cloud_cover < {max_cloud}",
        }

        response = requests.post(
            SENTINEL_CATALOG_URL,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=30,
            verify=SSL_VERIFY,
        )
        response.raise_for_status()

        features = response.json().get("features", [])

        # Extract unique dates, sorted chronologically (oldest first)
        dates = []
        seen_dates = set()
        for feature in features:
            date_str = feature["properties"]["datetime"][:10]
            if date_str not in seen_dates:
                seen_dates.add(date_str)
                dates.append(date_str)

        # Sort chronologically (oldest first) for proper time series ordering
        dates = sorted(dates)[:limit]
        logger.info(f"Found {len(dates)} available dates: {dates}")
        return dates

    # =========================================================================
    # Prithvi AI Segmentation
    # =========================================================================

    def run_prithvi(
        self,
        imagery_path: Path,
        output_suffix: str = "",
        real_date: str = "",
        max_retries: int = 3,
    ) -> tuple[Path, Path, Path]:
        """
        Run Prithvi-EO-2.0 flood segmentation with retry logic.

        Args:
            imagery_path: Path to Sentinel-2 GeoTIFF file
            output_suffix: Optional suffix for output filenames (e.g., "t0")
            real_date: Real satellite date for filename (e.g., "2021-09-02")
            max_retries: Maximum retry attempts for HuggingFace API

        Returns:
            Tuple of (original_path, flood_mask_path, overlay_path)
        """
        import time

        logger.info(f"Running Prithvi segmentation on {imagery_path}")

        last_error = None
        for attempt in range(max_retries):
            try:
                client = Client("ibm-nasa-geospatial/Prithvi-EO-2.0-Sen1Floods11-demo")

                result = client.predict(
                    data_file=handle_file(str(imagery_path)),
                    api_name="/partial",
                )

                if not isinstance(result, tuple) or len(result) != 3:
                    raise ValueError(f"Unexpected Prithvi result format: {result}")

                break  # Success - exit retry loop

            except Exception as e:
                last_error = e
                logger.warning(f"Prithvi attempt {attempt + 1}/{max_retries} failed: {e}")
                if attempt < max_retries - 1:
                    wait_time = (attempt + 1) * 5  # 5s, 10s, 15s
                    logger.info(f"Retrying in {wait_time}s...")
                    time.sleep(wait_time)
        else:
            # All retries failed
            raise RuntimeError(f"Prithvi failed after {max_retries} attempts: {last_error}")

        # Build filename with date and suffix
        # Format: nyc_flood_mask_2021-09-02_t0.webp
        date_part = f"_{real_date}" if real_date else ""
        suffix_part = f"_{output_suffix}" if output_suffix else ""
        output_names = [
            f"nyc_original{date_part}{suffix_part}.webp",
            f"nyc_flood_mask{date_part}{suffix_part}.webp",
            f"nyc_overlay{date_part}{suffix_part}.webp",
        ]
        output_paths = []

        for temp_path, name in zip(result, output_names):
            if os.path.exists(temp_path):
                output_path = OUTPUT_DIR / name
                shutil.copy(temp_path, output_path)
                output_paths.append(output_path)
                logger.info(f"Saved: {output_path}")

        return tuple(output_paths)

    # =========================================================================
    # Time Series Detection
    # =========================================================================

    def fetch_time_series(
        self,
        bbox: list[float],
        start_date: str,
        end_date: str,
        num_images: int = 5,
        time_window_hours: int = 1,
    ) -> list[dict[str, Any]]:
        """
        Fetch multiple Sentinel-2 images as a time series.

        Creates a dedicated directory with:
        - Timestamped files (prefix for sorting)
        - Markdown analysis with image references

        Args:
            bbox: Bounding box
            start_date: Start date 'YYYY-MM-DD'
            end_date: End date 'YYYY-MM-DD'
            num_images: Number of images to generate
            time_window_hours: Time window between images in hours

        Returns:
            List of dicts with imagery paths and generated timestamps
        """
        import uuid

        logger.info(f"Fetching {num_images}-image time series: {start_date} to {end_date}")

        # Create detection directory with unique ID
        run_id = uuid.uuid4().hex[:6]  # Short 6-char unique ID
        detection_dir = OUTPUT_DIR / f"timeseries_{start_date}_to_{end_date}_{run_id}"
        detection_dir.mkdir(parents=True, exist_ok=True)
        logger.info(f"Detection directory: {detection_dir}")

        # Find available dates
        dates = self.search_available_dates(bbox, start_date, end_date, limit=num_images)

        if len(dates) < num_images:
            logger.warning(f"Only found {len(dates)} images (requested {num_images})")

        results = []
        base_time = datetime.strptime(start_date, "%Y-%m-%d")

        for i, date in enumerate(dates):
            logger.info(f"[{i+1}/{len(dates)}] Processing {date}")

            # Fetch imagery with timestamp prefix
            imagery_path = self._fetch_imagery_to_dir(
                bbox, date, detection_dir, index=i
            )

            # Run Prithvi segmentation with timestamp prefix
            original, flood_mask, overlay = self._run_prithvi_to_dir(
                imagery_path, detection_dir, date, index=i
            )

            # Calculate generated timestamp
            generated_time = base_time + timedelta(hours=i * time_window_hours)

            results.append({
                "index": i,
                "real_date": date,
                "generated_timestamp": generated_time.isoformat(),
                "generated_hour": i * time_window_hours,
                "label": f"T+{i * time_window_hours}h",
                "imagery_path": str(imagery_path),
                "original_path": str(original),
                "flood_mask_path": str(flood_mask),
                "overlay_path": str(overlay),
            })

        # Generate markdown analysis
        self._generate_analysis_markdown(detection_dir, results, bbox, start_date, end_date, run_id)

        logger.info(f"Time series complete: {len(results)} images in {detection_dir}")

        # Add metadata to results
        return {
            "run_id": run_id,
            "detection_dir": str(detection_dir),
            "start_date": start_date,
            "end_date": end_date,
            "images": results,
        }

    def _fetch_imagery_to_dir(
        self,
        bbox: list[float],
        target_date: str,
        output_dir: Path,
        index: int,
    ) -> Path:
        """Fetch imagery to specific directory with timestamp prefix."""
        token = self._ensure_token()

        time_from = f"{target_date}T00:00:00Z"
        time_to = f"{target_date}T23:59:59Z"

        payload = {
            "input": {
                "bounds": {
                    "bbox": bbox,
                    "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"},
                },
                "data": [
                    {
                        "type": "sentinel-2-l1c",
                        "dataFilter": {
                            "timeRange": {"from": time_from, "to": time_to},
                            "maxCloudCoverage": 30,
                        },
                    }
                ],
            },
            "output": {
                "width": 512,
                "height": 512,
                "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}],
            },
            "evalscript": EVALSCRIPT_6BAND,
        }

        response = requests.post(
            SENTINEL_PROCESS_URL,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=60,
            verify=SSL_VERIFY,
        )
        response.raise_for_status()

        # Timestamp prefix format: YYYY-MM-DD_tN_sentinel.tif
        filename = f"{target_date}_t{index}_sentinel.tif"
        output_path = output_dir / filename

        with open(output_path, "wb") as f:
            f.write(response.content)

        logger.info(f"Downloaded: {output_path}")
        return output_path

    def _run_prithvi_to_dir(
        self,
        imagery_path: Path,
        output_dir: Path,
        real_date: str,
        index: int,
        max_retries: int = 3,
    ) -> tuple[Path, Path, Path]:
        """Run Prithvi and save to specific directory with timestamp prefix."""
        import time

        logger.info(f"Running Prithvi segmentation on {imagery_path}")

        last_error = None
        for attempt in range(max_retries):
            try:
                client = Client("ibm-nasa-geospatial/Prithvi-EO-2.0-Sen1Floods11-demo")
                result = client.predict(
                    data_file=handle_file(str(imagery_path)),
                    api_name="/partial",
                )
                if not isinstance(result, tuple) or len(result) != 3:
                    raise ValueError(f"Unexpected Prithvi result: {result}")
                break
            except Exception as e:
                last_error = e
                logger.warning(f"Prithvi attempt {attempt + 1}/{max_retries} failed: {e}")
                if attempt < max_retries - 1:
                    time.sleep((attempt + 1) * 5)
        else:
            raise RuntimeError(f"Prithvi failed after {max_retries} attempts: {last_error}")

        # Timestamp prefix format: YYYY-MM-DD_tN_type.webp
        output_names = [
            f"{real_date}_t{index}_original.webp",
            f"{real_date}_t{index}_flood_mask.webp",
            f"{real_date}_t{index}_overlay.webp",
        ]
        output_paths = []

        for temp_path, name in zip(result, output_names):
            if os.path.exists(temp_path):
                output_path = output_dir / name
                shutil.copy(temp_path, output_path)
                output_paths.append(output_path)
                logger.info(f"Saved: {output_path}")

        return tuple(output_paths)

    def _generate_analysis_markdown(
        self,
        output_dir: Path,
        results: list[dict],
        bbox: list[float],
        start_date: str,
        end_date: str,
        run_id: str = "",
    ) -> Path:
        """Generate markdown analysis file with image references."""
        md_path = output_dir / "analysis.md"

        lines = [
            f"# Flood Detection Analysis",
            f"",
            f"**Run ID:** `{run_id}`",
            f"**Date Range:** {start_date} to {end_date}",
            f"**Bounding Box:** {bbox}",
            f"**Images Processed:** {len(results)}",
            f"**Generated:** {datetime.utcnow().isoformat()}",
            f"",
            f"---",
            f"",
            f"## Timeline",
            f"",
        ]

        for r in results:
            lines.extend([
                f"### {r['label']} - {r['real_date']}",
                f"",
                f"| Type | File |",
                f"|------|------|",
                f"| Sentinel-2 Raw | `{Path(r['imagery_path']).name}` |",
                f"| Original RGB | `{Path(r['original_path']).name}` |",
                f"| **Flood Mask** | `{Path(r['flood_mask_path']).name}` |",
                f"| Overlay | `{Path(r['overlay_path']).name}` |",
                f"",
                f"**Flood Mask:**",
                f"",
                f"![Flood Mask]({Path(r['flood_mask_path']).name})",
                f"",
                f"**Overlay:**",
                f"",
                f"![Overlay]({Path(r['overlay_path']).name})",
                f"",
                f"---",
                f"",
            ])

        lines.extend([
            f"## File Listing",
            f"",
            f"```",
        ])
        for r in results:
            lines.append(f"{Path(r['imagery_path']).name}")
            lines.append(f"{Path(r['original_path']).name}")
            lines.append(f"{Path(r['flood_mask_path']).name}")
            lines.append(f"{Path(r['overlay_path']).name}")
        lines.extend([
            f"```",
            f"",
        ])

        with open(md_path, "w") as f:
            f.write("\n".join(lines))

        logger.info(f"Generated analysis: {md_path}")
        return md_path

    # =========================================================================
    # Single Detection (Async API)
    # =========================================================================

    async def detect(
        self,
        detection_id: str,
        bbox: list[float],
        days_back: int = 30,
    ) -> dict[str, Any]:
        """
        Run flood detection pipeline asynchronously.

        Args:
            detection_id: UUID of the detection record
            bbox: Bounding box [min_lon, min_lat, max_lon, max_lat]
            days_back: Days to search for imagery

        Returns:
            Detection results including GeoJSON flood mask
        """
        logger.info(f"Starting detection {detection_id} for bbox {bbox}")

        self._update_status(detection_id, "processing")

        try:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                self.executor,
                self._run_detection_sync,
                detection_id,
                bbox,
                days_back,
            )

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
        """Synchronous detection (runs in thread pool)."""
        logger.info(f"[{detection_id}] Fetching Sentinel-2 imagery...")
        imagery_path = self.fetch_imagery(bbox, days_back)

        logger.info(f"[{detection_id}] Running Prithvi flood segmentation...")
        original_path, flood_mask_path, overlay_path = self.run_prithvi(imagery_path)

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

    # =========================================================================
    # Time Series Detection (Async API)
    # =========================================================================

    async def detect_timeseries(
        self,
        series_id: str,
        bbox: list[float],
        start_date: str,
        end_date: str,
        num_images: int = 5,
        time_window_hours: int = 1,
    ) -> list[dict[str, Any]]:
        """
        Run time-series flood detection asynchronously.

        Args:
            series_id: UUID of the time series record
            bbox: Bounding box
            start_date: Start date 'YYYY-MM-DD'
            end_date: End date 'YYYY-MM-DD'
            num_images: Number of images
            time_window_hours: Hours between generated timestamps

        Returns:
            List of detection results
        """
        logger.info(f"Starting time series {series_id}")

        try:
            loop = asyncio.get_event_loop()
            results = await loop.run_in_executor(
                self.executor,
                self.fetch_time_series,
                bbox,
                start_date,
                end_date,
                num_images,
                time_window_hours,
            )

            logger.info(f"Time series {series_id} completed: {len(results)} images")
            return results

        except Exception as e:
            logger.error(f"Time series {series_id} failed: {e}", exc_info=True)
            raise

    # =========================================================================
    # Helper Methods
    # =========================================================================

    def _mask_to_geojson(self, mask_path: Path, bbox: list[float]) -> dict[str, Any]:
        """Convert flood mask to GeoJSON (placeholder - uses bbox)."""
        min_lon, min_lat, max_lon, max_lat = bbox

        return {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"class": "flood", "confidence": 0.8},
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
        """Calculate bounding box area in square kilometers."""
        min_lon, min_lat, max_lon, max_lat = bbox
        lat_center = (min_lat + max_lat) / 2
        km_per_deg_lon = 111.32 * math.cos(math.radians(lat_center))
        km_per_deg_lat = 111.32
        width_km = (max_lon - min_lon) * km_per_deg_lon
        height_km = (max_lat - min_lat) * km_per_deg_lat
        return width_km * height_km

    def _estimate_coverage(self, mask_path: Path) -> float:
        """Estimate flood coverage (placeholder - returns 30%)."""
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


# Singleton instance
_service: Optional[FloodDetectionService] = None


def get_flood_detection_service() -> FloodDetectionService:
    """Get the flood detection service singleton."""
    global _service
    if _service is None:
        _service = FloodDetectionService()
    return _service
