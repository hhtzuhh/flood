"""
Test Script for Sentinel Hub API

This script tests fetching Sentinel-2 imagery from Sentinel Hub.

Requirements:
    pip install requests python-dotenv

Setup:
    1. Sign up at https://www.sentinel-hub.com/
    2. Create OAuth client in dashboard
    3. Create .env file with:
       SENTINEL_HUB_CLIENT_ID=your_client_id
       SENTINEL_HUB_CLIENT_SECRET=your_client_secret

Usage:
    python test/test_sentinel_hub.py
"""

import os
import requests
import json
from dotenv import load_dotenv
from pathlib import Path

# Load environment variables from test/.env file
env_path = Path(__file__).parent / '.env'
load_dotenv(dotenv_path=env_path)

def get_access_token(client_id, client_secret):
    """Get OAuth2 access token from Sentinel Hub"""

    print("1. Getting OAuth2 access token...")

    token_url = "https://services.sentinel-hub.com/auth/realms/main/protocol/openid-connect/token"

    headers = {
        'Content-Type': 'application/x-www-form-urlencoded'
    }

    data = {
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret
    }

    try:
        response = requests.post(token_url, headers=headers, data=data, timeout=10)
        response.raise_for_status()
        token_data = response.json()
        print("✅ Access token obtained")
        print(f"   Token expires in: {token_data.get('expires_in', 'unknown')} seconds")
        return token_data["access_token"]
    except Exception as e:
        print(f"❌ Failed to get token: {e}")
        if hasattr(e, 'response') and e.response:
            print(f"   Response: {e.response.text}")
        return None

def search_sentinel2_imagery(token, bbox, date_range):
    """Search for available Sentinel-2 imagery"""

    print("\n2. Searching for Sentinel-2 imagery...")

    catalog_url = "https://services.sentinel-hub.com/api/v1/catalog/1.0.0/search"

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    # Search parameters
    payload = {
        "bbox": bbox,
        "datetime": date_range,
        "collections": ["sentinel-2-l1c"],
        "limit": 5
    }

    try:
        response = requests.post(catalog_url, headers=headers, json=payload, timeout=15)
        response.raise_for_status()
        results = response.json()

        num_results = len(results.get("features", []))
        print(f"✅ Found {num_results} Sentinel-2 scenes")

        if num_results > 0:
            # Show first result
            feature = results["features"][0]
            print(f"\n   Sample scene:")
            print(f"   - ID: {feature.get('id')}")
            print(f"   - Date: {feature.get('properties', {}).get('datetime')}")
            print(f"   - Cloud cover: {feature.get('properties', {}).get('eo:cloud_cover')}%")

        return results
    except Exception as e:
        print(f"❌ Search failed: {e}")
        return None

def fetch_sentinel2_bands(token, bbox, time_range):
    """Fetch Sentinel-2 imagery with specific bands for Prithvi"""

    print("\n3. Fetching Sentinel-2 bands (Blue, Green, Red, NIR, SWIR1, SWIR2)...")

    process_url = "https://services.sentinel-hub.com/api/v1/process"

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    # Evalscript to extract Prithvi bands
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
                "properties": {
                    "crs": "http://www.opengis.net/def/crs/EPSG/0/4326"
                }
            },
            "data": [
                {
                    "type": "sentinel-2-l1c",
                    "dataFilter": {
                        "timeRange": {
                            "from": time_range[0],
                            "to": time_range[1]
                        }
                    }
                }
            ]
        },
        "output": {
            "width": 512,
            "height": 512,
            "responses": [
                {
                    "identifier": "default",
                    "format": {
                        "type": "image/tiff"
                    }
                }
            ]
        },
        "evalscript": evalscript
    }

    try:
        response = requests.post(process_url, headers=headers, json=payload, timeout=30)
        response.raise_for_status()

        # Save the output
        output_path = "test/sentinel2_output.tif"
        with open(output_path, "wb") as f:
            f.write(response.content)

        file_size = os.path.getsize(output_path) / 1024  # KB
        print(f"✅ Image downloaded: {output_path} ({file_size:.1f} KB)")

        return output_path
    except Exception as e:
        print(f"❌ Image fetch failed: {e}")
        if hasattr(e, 'response') and e.response is not None:
            print(f"   Response: {e.response.text}")
        return None

def test_sentinel_hub_api():
    """Main test function"""

    print("=" * 60)
    print("Testing Sentinel Hub API")
    print("=" * 60)

    # Get credentials from environment
    client_id = os.getenv("SENTINEL_HUB_CLIENT_ID")
    client_secret = os.getenv("SENTINEL_HUB_CLIENT_SECRET")

    if not client_id or not client_secret:
        print("\n❌ Missing credentials!")
        print("\nPlease set environment variables:")
        print("  export SENTINEL_HUB_CLIENT_ID='your_client_id'")
        print("  export SENTINEL_HUB_CLIENT_SECRET='your_client_secret'")
        print("\nGet credentials from: https://www.sentinel-hub.com/")
        return False

    print(f"\n✅ Credentials found")
    print(f"   Client ID: {client_id[:10]}...")

    # Get access token
    token = get_access_token(client_id, client_secret)
    if not token:
        return False

    # Test area: San Francisco (known flood-prone area for testing)
    bbox = [-122.5, 37.7, -122.4, 37.8]
    date_range = "2024-01-01T00:00:00Z/2024-01-31T23:59:59Z"

    print(f"\n   Test location: San Francisco")
    print(f"   Date range: January 2024")

    # Search for imagery
    search_results = search_sentinel2_imagery(token, bbox, date_range)
    if not search_results:
        return False

    # Fetch actual image data
    time_range = ("2024-01-01T00:00:00Z", "2024-01-31T23:59:59Z")
    output_path = fetch_sentinel2_bands(token, bbox, time_range)

    if output_path:
        print("\n✅ You can now use this image with Prithvi:")
        print(f"   python test/test_prithvi.py  # Update to use {output_path}")
        return True

    return False

def main():
    result = test_sentinel_hub_api()

    print("\n" + "=" * 60)
    if result:
        print("✅ TEST PASSED: Sentinel Hub API works!")
        print("\nNext steps:")
        print("1. Use sentinel2_output.tif with Prithvi for flood detection")
        print("2. Integrate into main application workflow")
    else:
        print("❌ TEST FAILED")
        print("\nAlternatives:")
        print("- Use Copernicus Open Access Hub (no API needed)")
        print("- Download sample imagery manually")
    print("=" * 60)

if __name__ == "__main__":
    main()
