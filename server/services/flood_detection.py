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

# Evalscript for Sentinel-1 SAR (VV + VH polarization)
EVALSCRIPT_SAR = """
//VERSION=3
function setup() {
  return {
    input: [{
      bands: ["VV", "VH"],
      units: "LINEAR_POWER"
    }],
    output: {
      bands: 2,
      sampleType: "FLOAT32"
    }
  };
}

function evaluatePixel(sample) {
  // Return VV and VH bands
  // Water appears dark (low backscatter) in SAR
  return [sample.VV, sample.VH];
}
"""

# Evalscript for SAR water detection (simple threshold)
EVALSCRIPT_SAR_WATER = """
//VERSION=3
function setup() {
  return {
    input: [{
      bands: ["VV", "VH"],
      units: "LINEAR_POWER"
    }],
    output: {
      bands: 3,
      sampleType: "AUTO"
    }
  };
}

function evaluatePixel(sample) {
  // Convert to dB
  let vv_db = 10 * Math.log10(sample.VV);
  let vh_db = 10 * Math.log10(sample.VH);

  // Water detection threshold (water is typically < -15 dB for VV)
  let is_water = (vv_db < -15) ? 1 : 0;

  // Return: VV (normalized), VH (normalized), water mask
  let vv_norm = (vv_db + 25) / 25;  // Normalize -25 to 0 dB -> 0 to 1
  let vh_norm = (vh_db + 30) / 25;  // Normalize -30 to -5 dB -> 0 to 1

  return [vv_norm, vh_norm, is_water];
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

    def search_sar_dates(
        self,
        bbox: list[float],
        start_date: str,
        end_date: str,
        limit: int = 5,
    ) -> list[str]:
        """
        Search Sentinel Hub Catalog for available Sentinel-1 SAR dates.

        SAR can see through clouds, so no cloud filter needed.
        """
        token = self._ensure_token()

        logger.info(f"Searching for SAR images: {start_date} to {end_date}")

        payload = {
            "bbox": bbox,
            "datetime": f"{start_date}T00:00:00Z/{end_date}T23:59:59Z",
            "collections": ["sentinel-1-grd"],
            "limit": 100,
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

        dates = []
        seen_dates = set()
        for feature in features:
            date_str = feature["properties"]["datetime"][:10]
            if date_str not in seen_dates:
                seen_dates.add(date_str)
                dates.append(date_str)

        dates = sorted(dates)[:limit]
        logger.info(f"Found {len(dates)} SAR dates: {dates}")
        return dates

    # =========================================================================
    # Sentinel-1 SAR Imagery (Cloud-Penetrating)
    # =========================================================================

    def fetch_sar_imagery(
        self,
        bbox: list[float],
        target_date: str,
        output_dir: Path,
        index: int = 0,
    ) -> Path:
        """
        Fetch Sentinel-1 SAR imagery for a specific date.

        SAR (Synthetic Aperture Radar) can see through clouds and
        detects water by low radar backscatter.

        Args:
            bbox: Bounding box
            target_date: Date string 'YYYY-MM-DD'
            output_dir: Output directory
            index: Time series index

        Returns:
            Path to downloaded GeoTIFF file
        """
        token = self._ensure_token()

        time_from = f"{target_date}T00:00:00Z"
        time_to = f"{target_date}T23:59:59Z"

        logger.info(f"Fetching SAR imagery for {target_date}")

        payload = {
            "input": {
                "bounds": {
                    "bbox": bbox,
                    "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"},
                },
                "data": [
                    {
                        "type": "sentinel-1-grd",
                        "dataFilter": {
                            "timeRange": {"from": time_from, "to": time_to},
                            "acquisitionMode": "IW",
                            "polarization": "DV",  # Dual VV+VH
                        },
                        "processing": {
                            "orthorectify": True,
                            "backCoeff": "SIGMA0_ELLIPSOID",
                        },
                    }
                ],
            },
            "output": {
                "width": 512,
                "height": 512,
                "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}],
            },
            "evalscript": EVALSCRIPT_SAR_WATER,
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

        filename = f"{target_date}_t{index}_sar.tif"
        output_path = output_dir / filename

        with open(output_path, "wb") as f:
            f.write(response.content)

        logger.info(f"SAR downloaded: {output_path}")
        return output_path

    def create_sar_water_mask(
        self,
        sar_path: Path,
        output_dir: Path,
        real_date: str,
        index: int,
        threshold_db: float = -15.0,
    ) -> Path:
        """
        Create water mask from SAR imagery using threshold.

        Water appears dark (low backscatter) in SAR images.
        Typical threshold: VV < -15 dB indicates water.

        Args:
            sar_path: Path to SAR GeoTIFF
            output_dir: Output directory
            real_date: Date for filename
            index: Time series index
            threshold_db: VV threshold in dB (default -15)

        Returns:
            Path to water mask PNG
        """
        from PIL import Image
        import numpy as np

        logger.info(f"Creating SAR water mask from {sar_path}")

        # Read the SAR TIFF (3 bands: VV_norm, VH_norm, water_mask)
        try:
            import rasterio
            with rasterio.open(sar_path) as src:
                data = src.read()
                # Band 3 is the water mask (0 or 1)
                water_mask = data[2] if data.shape[0] >= 3 else (data[0] < 0.4)
        except ImportError:
            # Fallback without rasterio
            img = Image.open(sar_path)
            data = np.array(img)
            if len(data.shape) == 3:
                # Use first band with threshold
                water_mask = data[:, :, 0] < 100  # Low values = water
            else:
                water_mask = data < 100

        # Convert to image
        mask_img = Image.fromarray((water_mask * 255).astype(np.uint8))

        filename = f"{real_date}_t{index}_sar_water_mask.png"
        output_path = output_dir / filename
        mask_img.save(output_path)

        logger.info(f"SAR water mask saved: {output_path}")
        return output_path

    # =========================================================================
    # Change Detection (Before/After Comparison)
    # =========================================================================

    def compute_flood_change(
        self,
        before_mask_path: Path,
        after_mask_path: Path,
        output_dir: Path,
        before_date: str,
        after_date: str,
    ) -> Path:
        """
        Compute flood change by comparing before/after water masks.

        Creates a change map showing:
        - New water (flooding): RED
        - Receded water: BLUE
        - Permanent water: WHITE
        - Dry land: BLACK

        Args:
            before_mask_path: Path to before flood mask
            after_mask_path: Path to after flood mask
            output_dir: Output directory
            before_date: Before date for filename
            after_date: After date for filename

        Returns:
            Path to change detection image
        """
        from PIL import Image
        import numpy as np

        logger.info(f"Computing flood change: {before_date} → {after_date}")

        # Load masks
        before = np.array(Image.open(before_mask_path).convert('L')) > 128
        after = np.array(Image.open(after_mask_path).convert('L')) > 128

        # Resize if needed
        if before.shape != after.shape:
            after_img = Image.open(after_mask_path).convert('L').resize(
                (before.shape[1], before.shape[0]), Image.NEAREST
            )
            after = np.array(after_img) > 128

        # Compute changes
        # permanent_water: before=1, after=1 -> WHITE
        # new_water (flood): before=0, after=1 -> RED
        # receded_water: before=1, after=0 -> BLUE
        # dry_land: before=0, after=0 -> BLACK

        change_img = np.zeros((*before.shape, 3), dtype=np.uint8)

        # Permanent water = WHITE
        permanent = before & after
        change_img[permanent] = [255, 255, 255]

        # New water (flooding) = RED
        new_water = ~before & after
        change_img[new_water] = [255, 0, 0]

        # Receded water = BLUE
        receded = before & ~after
        change_img[receded] = [0, 0, 255]

        # Dry land stays BLACK (already initialized to 0)

        # Save
        result = Image.fromarray(change_img)
        filename = f"change_{before_date}_to_{after_date}.png"
        output_path = output_dir / filename
        result.save(output_path)

        # Calculate statistics
        total_pixels = before.size
        new_flood_pct = (np.sum(new_water) / total_pixels) * 100
        receded_pct = (np.sum(receded) / total_pixels) * 100

        logger.info(f"Change detection saved: {output_path}")
        logger.info(f"  New flooding: {new_flood_pct:.2f}%")
        logger.info(f"  Receded water: {receded_pct:.2f}%")

        return output_path, new_flood_pct, receded_pct

    # =========================================================================
    # Combined SAR + Change Detection Time Series
    # =========================================================================

    def fetch_sar_time_series(
        self,
        bbox: list[float],
        start_date: str,
        end_date: str,
        num_images: int = 5,
        time_window_hours: int = 1,
    ) -> dict[str, Any]:
        """
        Fetch Sentinel-1 SAR time series with automatic water detection.

        SAR advantages:
        - Sees through clouds
        - Works day/night
        - Direct water detection via radar backscatter

        Args:
            bbox: Bounding box
            start_date: Start date 'YYYY-MM-DD'
            end_date: End date 'YYYY-MM-DD'
            num_images: Number of images to fetch
            time_window_hours: Simulated time window

        Returns:
            Dict with results and change detection
        """
        import uuid

        logger.info(f"Fetching SAR time series: {start_date} to {end_date}")

        run_id = uuid.uuid4().hex[:6]
        detection_dir = OUTPUT_DIR / f"sar_{start_date}_to_{end_date}_{run_id}"
        detection_dir.mkdir(parents=True, exist_ok=True)

        # Find available SAR dates
        dates = self.search_sar_dates(bbox, start_date, end_date, limit=num_images)

        if len(dates) < 2:
            logger.warning(f"Need at least 2 SAR images for change detection, found {len(dates)}")

        results = []
        base_time = datetime.strptime(start_date, "%Y-%m-%d")

        for i, date in enumerate(dates):
            logger.info(f"[{i+1}/{len(dates)}] Processing SAR {date}")

            # Fetch SAR imagery
            sar_path = self.fetch_sar_imagery(bbox, date, detection_dir, index=i)

            # Create water mask
            mask_path = self.create_sar_water_mask(sar_path, detection_dir, date, i)

            generated_time = base_time + timedelta(hours=i * time_window_hours)

            results.append({
                "index": i,
                "real_date": date,
                "generated_timestamp": generated_time.isoformat(),
                "label": f"T+{i * time_window_hours}h",
                "sar_path": str(sar_path),
                "water_mask_path": str(mask_path),
            })

        # Compute change detection if we have before/after
        change_results = []
        if len(results) >= 2:
            for i in range(len(results) - 1):
                before = results[i]
                after = results[i + 1]

                change_path, new_flood_pct, receded_pct = self.compute_flood_change(
                    Path(before["water_mask_path"]),
                    Path(after["water_mask_path"]),
                    detection_dir,
                    before["real_date"],
                    after["real_date"],
                )

                change_results.append({
                    "before_date": before["real_date"],
                    "after_date": after["real_date"],
                    "change_map_path": str(change_path),
                    "new_flooding_pct": new_flood_pct,
                    "receded_water_pct": receded_pct,
                })

        # Generate analysis markdown
        self._generate_sar_analysis_markdown(
            detection_dir, results, change_results, bbox, start_date, end_date, run_id
        )

        logger.info(f"SAR time series complete: {len(results)} images")

        return {
            "run_id": run_id,
            "detection_dir": str(detection_dir),
            "sensor": "Sentinel-1 SAR",
            "start_date": start_date,
            "end_date": end_date,
            "images": results,
            "change_detection": change_results,
        }

    def _generate_sar_analysis_markdown(
        self,
        output_dir: Path,
        results: list[dict],
        change_results: list[dict],
        bbox: list[float],
        start_date: str,
        end_date: str,
        run_id: str,
    ) -> Path:
        """Generate markdown analysis for SAR time series."""
        md_path = output_dir / "analysis.md"

        lines = [
            f"# SAR Flood Detection Analysis",
            f"",
            f"**Sensor:** Sentinel-1 SAR (Cloud-Penetrating Radar)",
            f"**Run ID:** `{run_id}`",
            f"**Date Range:** {start_date} to {end_date}",
            f"**Bounding Box:** {bbox}",
            f"**Images Processed:** {len(results)}",
            f"**Generated:** {datetime.utcnow().isoformat()}",
            f"",
            f"## SAR Advantages",
            f"- Sees through clouds and rain",
            f"- Works day and night",
            f"- Water appears dark (low radar backscatter)",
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
                f"| SAR Raw | `{Path(r['sar_path']).name}` |",
                f"| **Water Mask** | `{Path(r['water_mask_path']).name}` |",
                f"",
                f"![Water Mask]({Path(r['water_mask_path']).name})",
                f"",
                f"---",
                f"",
            ])

        if change_results:
            lines.extend([
                f"## Change Detection",
                f"",
                f"**Legend:**",
                f"- 🔴 RED = New water (flooding)",
                f"- 🔵 BLUE = Receded water",
                f"- ⚪ WHITE = Permanent water",
                f"- ⚫ BLACK = Dry land",
                f"",
            ])

            for cr in change_results:
                lines.extend([
                    f"### {cr['before_date']} → {cr['after_date']}",
                    f"",
                    f"- **New Flooding:** {cr['new_flooding_pct']:.2f}%",
                    f"- **Receded Water:** {cr['receded_water_pct']:.2f}%",
                    f"",
                    f"![Change Map]({Path(cr['change_map_path']).name})",
                    f"",
                    f"---",
                    f"",
                ])

        with open(md_path, "w") as f:
            f.write("\n".join(lines))

        logger.info(f"SAR analysis saved: {md_path}")
        return md_path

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
