"""
NYC Flood Detection MVP

Fetches NYC Sentinel-2 imagery from Sentinel Hub and runs flood segmentation
via Prithvi-EO-2.0 on HuggingFace.

Usage:
    python run_flood_detection.py
"""

import os
import requests
from datetime import datetime, timedelta
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# NYC Test Location - Lower Manhattan / Hudson River area
NYC_BBOX = [-74.02, 40.70, -73.97, 40.75]

# Output directory
OUTPUT_DIR = Path("outputs")


def get_sentinel_token():
    """Get OAuth2 access token from Sentinel Hub."""
    client_id = os.getenv("SENTINEL_HUB_CLIENT_ID")
    client_secret = os.getenv("SENTINEL_HUB_CLIENT_SECRET")

    if not client_id or not client_secret:
        raise ValueError(
            "Missing Sentinel Hub credentials. "
            "Set SENTINEL_HUB_CLIENT_ID and SENTINEL_HUB_CLIENT_SECRET in .env"
        )

    token_url = "https://services.sentinel-hub.com/auth/realms/main/protocol/openid-connect/token"

    response = requests.post(
        token_url,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=10,
    )
    response.raise_for_status()

    token = response.json()["access_token"]
    print(f"✅ Sentinel Hub token obtained")
    return token


def fetch_nyc_imagery(token, bbox=NYC_BBOX, days_back=30):
    """
    Fetch Sentinel-2 6-band imagery for NYC area.

    Returns path to downloaded GeoTIFF file.
    """
    print(f"📡 Fetching Sentinel-2 imagery for NYC...")
    print(f"   Bbox: {bbox}")

    # Calculate date range (last N days)
    end_date = datetime.utcnow()
    start_date = end_date - timedelta(days=days_back)
    time_from = start_date.strftime("%Y-%m-%dT00:00:00Z")
    time_to = end_date.strftime("%Y-%m-%dT23:59:59Z")

    print(f"   Date range: {start_date.date()} to {end_date.date()}")

    process_url = "https://services.sentinel-hub.com/api/v1/process"

    # Evalscript to extract 6 bands required by Prithvi
    evalscript = """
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
        "evalscript": evalscript,
    }

    response = requests.post(
        process_url,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=60,
    )
    response.raise_for_status()

    # Save the output
    OUTPUT_DIR.mkdir(exist_ok=True)
    output_path = OUTPUT_DIR / "nyc_sentinel.tif"

    with open(output_path, "wb") as f:
        f.write(response.content)

    file_size = output_path.stat().st_size / 1024
    print(f"✅ Imagery downloaded: {output_path} ({file_size:.1f} KB)")

    return output_path


def main():
    """Main pipeline orchestration."""
    print("=" * 60)
    print("NYC Flood Detection MVP")
    print("=" * 60)

    # Step 1: Get Sentinel Hub token
    token = get_sentinel_token()

    # Step 2: Fetch NYC imagery
    imagery_path = fetch_nyc_imagery(token)

    print("\n" + "=" * 60)
    print("✅ Sentinel Hub imagery fetch complete!")
    print(f"   Output: {imagery_path}")
    print("=" * 60)

    # TODO: Step 3 - Run Prithvi flood segmentation


if __name__ == "__main__":
    main()
