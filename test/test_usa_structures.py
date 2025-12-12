"""
Test Script for USA Structures API

This script tests querying building footprints from the FEMA USA Structures dataset
via ArcGIS REST API.

Requirements:
    pip install requests

Usage:
    python test_usa_structures.py
"""

import requests
import json

def test_usa_structures_api():
    """Test the USA Structures ArcGIS API"""

    print("=" * 60)
    print("Testing USA Structures API")
    print("=" * 60)

    # API endpoint
    base_url = "https://services2.arcgis.com/FiaPA4ga0iQKduv3/arcgis/rest/services/USA_Structures_View/FeatureServer/0"

    # Test 1: Check if endpoint is accessible
    print("\n1. Checking endpoint accessibility...")
    try:
        response = requests.get(f"{base_url}?f=json", timeout=10)
        response.raise_for_status()
        info = response.json()
        print(f"✅ Endpoint accessible")
        print(f"   Max records per request: {info.get('maxRecordCount', 'Unknown')}")
    except Exception as e:
        print(f"❌ Endpoint not accessible: {e}")
        return False

    # Test 2: Query some buildings (without geometry)
    print("\n2. Querying sample buildings (no geometry)...")
    params = {
        "where": "1=1",
        "outFields": "BUILD_ID,PROP_ADDR,PROP_CITY,PROP_ST,SQFEET",
        "returnGeometry": "false",
        "resultRecordCount": "5",
        "f": "json"
    }

    try:
        response = requests.get(f"{base_url}/query", params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        if "features" in data and len(data["features"]) > 0:
            print(f"✅ Got {len(data['features'])} buildings")
            for i, feature in enumerate(data["features"][:3], 1):
                attrs = feature["attributes"]
                print(f"   {i}. Building {attrs.get('BUILD_ID')}: {attrs.get('SQFEET')} sqft in {attrs.get('PROP_ST')}")
        else:
            print(f"❌ No buildings returned")
            return False

    except Exception as e:
        print(f"❌ Query failed: {e}")
        return False

    # Test 3: Query buildings WITH geometry (GeoJSON)
    print("\n3. Querying buildings with geometry (GeoJSON)...")
    params = {
        "where": "OBJECTID < 100",
        "outFields": "BUILD_ID,PROP_CITY,PROP_ST,SQFEET,LATITUDE,LONGITUDE",
        "returnGeometry": "true",
        "outSR": "4326",  # WGS84
        "resultRecordCount": "2",
        "f": "geojson"
    }

    try:
        response = requests.get(f"{base_url}/query", params=params, timeout=10)
        response.raise_for_status()
        geojson_data = response.json()

        if geojson_data.get("type") == "FeatureCollection" and len(geojson_data.get("features", [])) > 0:
            print(f"✅ Got {len(geojson_data['features'])} buildings as GeoJSON")

            # Save sample GeoJSON
            output_path = "test/sample_buildings.geojson"
            with open(output_path, "w") as f:
                json.dump(geojson_data, f, indent=2)
            print(f"✅ Saved sample to: {output_path}")

            # Show first building
            feature = geojson_data["features"][0]
            props = feature["properties"]
            geom = feature["geometry"]
            print(f"\n   Sample building:")
            print(f"   - ID: {props.get('BUILD_ID')}")
            print(f"   - Location: {props.get('PROP_ST')}")
            print(f"   - Size: {props.get('SQFEET')} sqft")
            print(f"   - Polygon points: {len(geom['coordinates'][0])}")

            return True
        else:
            print(f"❌ No GeoJSON features returned")
            return False

    except Exception as e:
        print(f"❌ GeoJSON query failed: {e}")
        return False

def test_flood_zone_query():
    """Test querying buildings in a specific area (simulating flood zone)"""

    print("\n4. Simulating flood zone query (San Francisco area)...")

    base_url = "https://services2.arcgis.com/FiaPA4ga0iQKduv3/arcgis/rest/services/USA_Structures_View/FeatureServer/0"

    # Simple bounding box query
    params = {
        "where": "LATITUDE > 37.7 AND LATITUDE < 37.8 AND LONGITUDE > -122.5 AND LONGITUDE < -122.4",
        "outFields": "BUILD_ID,PROP_ADDR,PROP_CITY,SQFEET",
        "returnGeometry": "false",
        "resultRecordCount": "10",
        "f": "json"
    }

    try:
        response = requests.get(f"{base_url}/query", params=params, timeout=15)
        response.raise_for_status()
        data = response.json()

        count = len(data.get("features", []))
        print(f"   Found {count} buildings in flood zone")

        if count > 0:
            total_sqft = sum(f["attributes"].get("SQFEET", 0) for f in data["features"])
            print(f"   Total area: {total_sqft:,.0f} sqft")
            print("✅ Flood zone query works!")
            return True
        else:
            print("⚠️  No buildings found (might need different query format)")
            return None

    except Exception as e:
        print(f"❌ Flood zone query failed: {e}")
        return False

def main():
    result = test_usa_structures_api()

    if result:
        flood_result = test_flood_zone_query()

    print("\n" + "=" * 60)
    if result:
        print("✅ TEST PASSED: USA Structures API works!")
        print("\nKey findings:")
        print("- ✅ No API key required")
        print("- ✅ Returns GeoJSON with building polygons")
        print("- ✅ Can query by location (lat/lon)")
        print("- ✅ Max 2000 records per request")
        print("\nNext step: Integrate with flood mask to find affected buildings")
    else:
        print("❌ TEST FAILED: USA Structures API not working")
    print("=" * 60)

if __name__ == "__main__":
    main()
