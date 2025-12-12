"""
Test Script for Planet API (Sentinel-2 Access)

Planet provides simple API key authentication for accessing Sentinel-2 imagery.
Sentinel Hub free tier redirects to Planet.

Requirements:
    pip install requests python-dotenv

Setup:
    1. Sign up at https://www.planet.com/ (or via Sentinel Hub free tier)
    2. Get API key from Account Settings
    3. Add to test/.env:
       PLANET_API_KEY=your_api_key_here

Usage:
    python test/test_planet_api.py
"""

import os
import requests
import json
from dotenv import load_dotenv
from pathlib import Path
from datetime import datetime, timedelta

# Load environment variables from test/.env file
env_path = Path(__file__).parent / '.env'
load_dotenv(dotenv_path=env_path)

def test_planet_auth():
    """Test Planet API authentication"""

    print("1. Testing Planet API authentication...")

    api_key = os.getenv("PLANET_API_KEY")

    if not api_key:
        print("❌ No API key found!")
        print("\nAdd to test/.env:")
        print("PLANET_API_KEY=your_api_key_here")
        return None

    # Test auth by listing item types
    url = "https://api.planet.com/data/v1/item-types"

    try:
        response = requests.get(url, auth=(api_key, ""), timeout=10)
        response.raise_for_status()
        data = response.json()
        item_types = [item['id'] for item in data.get('item_types', [])]
        print("✅ Authentication successful!")
        print(f"   Available item types: {', '.join(item_types[:5])}")
        return api_key
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 401:
            print("❌ Invalid API key")
        else:
            print(f"❌ Auth failed: {e}")
        return None
    except Exception as e:
        print(f"❌ Connection failed: {e}")
        return None

def search_sentinel2_scenes(api_key, bbox, date_range):
    """Search for Sentinel-2 scenes in Planet's catalog"""

    print("\n2. Searching for Sentinel-2 scenes...")

    # Planet Data API search endpoint
    url = "https://api.planet.com/data/v1/quick-search"

    # Search filter
    search_filter = {
        "type": "AndFilter",
        "config": [
            {
                "type": "GeometryFilter",
                "field_name": "geometry",
                "config": {
                    "type": "Polygon",
                    "coordinates": [[
                        [bbox[0], bbox[1]],
                        [bbox[2], bbox[1]],
                        [bbox[2], bbox[3]],
                        [bbox[0], bbox[3]],
                        [bbox[0], bbox[1]]
                    ]]
                }
            },
            {
                "type": "DateRangeFilter",
                "field_name": "acquired",
                "config": {
                    "gte": date_range[0],
                    "lte": date_range[1]
                }
            }
        ]
    }

    # Request payload
    payload = {
        "item_types": ["Sentinel2L1C"],
        "filter": search_filter,
        "limit": 5
    }

    try:
        response = requests.post(
            url,
            auth=(api_key, ""),
            json=payload,
            timeout=15
        )
        response.raise_for_status()
        results = response.json()

        features = results.get("features", [])
        print(f"✅ Found {len(features)} Sentinel-2 scenes")

        if features:
            # Show first result
            feature = features[0]
            props = feature.get("properties", {})
            print(f"\n   Sample scene:")
            print(f"   - ID: {feature.get('id')}")
            print(f"   - Date: {props.get('acquired')}")
            print(f"   - Cloud cover: {props.get('cloud_cover', 0):.1f}%")

        return features

    except Exception as e:
        print(f"❌ Search failed: {e}")
        if hasattr(e, 'response') and e.response:
            print(f"   Response: {e.response.text[:200]}")
        return None

def download_sentinel2_thumbnail(api_key, scene_id):
    """Download a visual thumbnail of the scene"""

    print("\n3. Downloading scene thumbnail...")

    # Get asset information
    asset_url = f"https://api.planet.com/data/v1/item-types/Sentinel2L1C/items/{scene_id}/assets"

    try:
        # Get available assets
        response = requests.get(asset_url, auth=(api_key, ""), timeout=10)
        response.raise_for_status()
        assets = response.json()

        # Try to get visual asset (RGB thumbnail)
        if "visual" in assets:
            visual_url = assets["visual"].get("location")

            if visual_url:
                # Download thumbnail
                img_response = requests.get(visual_url, auth=(api_key, ""), timeout=30)
                img_response.raise_for_status()

                output_path = "test/sentinel2_thumbnail.png"
                with open(output_path, "wb") as f:
                    f.write(img_response.content)

                file_size = os.path.getsize(output_path) / 1024
                print(f"✅ Thumbnail downloaded: {output_path} ({file_size:.1f} KB)")
                return output_path

        print("⚠️  Visual asset not available, checking other assets...")
        print(f"   Available assets: {list(assets.keys())}")
        return None

    except Exception as e:
        print(f"❌ Download failed: {e}")
        return None

def test_planet_api():
    """Main test function"""

    print("=" * 60)
    print("Testing Planet API (Sentinel-2 Access)")
    print("=" * 60)

    # Test authentication
    api_key = test_planet_auth()
    if not api_key:
        return False

    # Test area: San Francisco
    bbox = [-122.5, 37.7, -122.4, 37.8]

    # Last 30 days
    end_date = datetime.now()
    start_date = end_date - timedelta(days=30)
    date_range = (
        start_date.strftime("%Y-%m-%dT00:00:00Z"),
        end_date.strftime("%Y-%m-%dT23:59:59Z")
    )

    print(f"\n   Location: San Francisco")
    print(f"   Date range: {start_date.strftime('%Y-%m-%d')} to {end_date.strftime('%Y-%m-%d')}")

    # Search for scenes
    scenes = search_sentinel2_scenes(api_key, bbox, date_range)

    if not scenes:
        print("\n⚠️  No scenes found. Try expanding date range or location.")
        return False

    # Try to download a thumbnail
    scene_id = scenes[0].get("id")
    thumbnail = download_sentinel2_thumbnail(api_key, scene_id)

    return True

def main():
    result = test_planet_api()

    print("\n" + "=" * 60)
    if result:
        print("✅ TEST PASSED: Planet API works!")
        print("\nNext steps:")
        print("1. Download full Sentinel-2 bands (B02-B12) for Prithvi")
        print("2. Process with Prithvi for flood detection")
        print("3. Integrate into streaming AI agent")
    else:
        print("❌ TEST FAILED")
        print("\nMake sure:")
        print("1. API key is correct in test/.env")
        print("2. You have access to Sentinel-2 data")
    print("=" * 60)

if __name__ == "__main__":
    main()
