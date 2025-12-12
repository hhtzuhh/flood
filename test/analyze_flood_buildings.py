"""
Flood-Building Overlay Analysis

This script overlays flood segmentation masks with USA Structures building data
to identify which buildings are affected by flooding.

Requirements:
    pip install rasterio shapely pillow requests numpy matplotlib

Usage:
    python test/analyze_flood_buildings.py

Input:
    - sentinel2_output.tif: Georeferenced satellite image
    - flood_mask.webp: Binary flood mask from Prithvi model

Output:
    - affected_buildings.geojson: Buildings intersecting with flood areas
    - flood_impact_report.txt: Summary statistics
    - flood_building_overlay.png: Visualization
"""

import os
import json
import requests
import numpy as np
from PIL import Image
import rasterio
from rasterio.transform import xy
from shapely.geometry import Polygon, Point, shape, mapping
from shapely.ops import unary_union
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import Polygon as MPLPolygon

def load_flood_mask(mask_path):
    """Load flood mask and convert to binary numpy array"""
    print(f"\nLoading flood mask from {mask_path}...")

    # Load the webp image
    img = Image.open(mask_path)

    # Convert to numpy array (assuming flood is bright/white pixels)
    mask_array = np.array(img)

    # If RGB, convert to grayscale
    if len(mask_array.shape) == 3:
        mask_array = np.mean(mask_array, axis=2)

    # Create binary mask (threshold at middle value)
    threshold = np.max(mask_array) * 0.5
    binary_mask = (mask_array > threshold).astype(np.uint8)

    flood_pixels = np.sum(binary_mask)
    total_pixels = binary_mask.size
    flood_percentage = (flood_pixels / total_pixels) * 100

    print(f"✅ Flood mask loaded: {mask_array.shape}")
    print(f"   Flood pixels: {flood_pixels:,} ({flood_percentage:.2f}%)")

    return binary_mask

def get_image_bounds(geotiff_path):
    """Extract geographic bounds from georeferenced TIFF"""
    print(f"\nExtracting coordinates from {geotiff_path}...")

    with rasterio.open(geotiff_path) as src:
        bounds = src.bounds
        crs = src.crs
        transform = src.transform

        print(f"✅ Image bounds extracted:")
        print(f"   CRS: {crs}")
        print(f"   Bounds: {bounds}")
        print(f"   West: {bounds.left:.6f}")
        print(f"   South: {bounds.bottom:.6f}")
        print(f"   East: {bounds.right:.6f}")
        print(f"   North: {bounds.top:.6f}")

        return {
            'bounds': bounds,
            'crs': crs,
            'transform': transform,
            'width': src.width,
            'height': src.height
        }

def query_buildings_in_area(bounds, max_buildings=1000):
    """Query USA Structures API for buildings in the flood area"""
    print(f"\nQuerying USA Structures API for buildings...")

    base_url = "https://services2.arcgis.com/FiaPA4ga0iQKduv3/arcgis/rest/services/USA_Structures_View/FeatureServer/0"

    # Build spatial query
    # Note: USA Structures uses lat/lon (EPSG:4326)
    params = {
        "where": f"LONGITUDE > {bounds.left} AND LONGITUDE < {bounds.right} AND LATITUDE > {bounds.bottom} AND LATITUDE < {bounds.top}",
        "outFields": "BUILD_ID,PROP_ADDR,PROP_CITY,PROP_ST,SQFEET,LATITUDE,LONGITUDE,STRUCT_TYP,RES_TYPE",
        "returnGeometry": "true",
        "outSR": "4326",  # WGS84
        "resultRecordCount": str(max_buildings),
        "f": "geojson"
    }

    try:
        response = requests.get(f"{base_url}/query", params=params, timeout=30)
        response.raise_for_status()
        geojson_data = response.json()

        building_count = len(geojson_data.get("features", []))

        if building_count > 0:
            print(f"✅ Found {building_count} buildings in area")

            # Calculate total area
            total_sqft = sum(
                f["properties"].get("SQFEET", 0)
                for f in geojson_data["features"]
            )
            print(f"   Total building area: {total_sqft:,.0f} sqft")

            return geojson_data
        else:
            print(f"⚠️  No buildings found in this area")
            print(f"   This might be a rural/undeveloped area")
            return {"type": "FeatureCollection", "features": []}

    except Exception as e:
        print(f"❌ Failed to query buildings: {e}")
        return {"type": "FeatureCollection", "features": []}

def pixel_to_coords(row, col, transform):
    """Convert pixel coordinates to geographic coordinates"""
    x, y = rasterio.transform.xy(transform, row, col)
    return x, y

def check_building_flood_intersection(building_geom, flood_mask, geo_info):
    """Check if a building intersects with flooded pixels"""

    building_shape = shape(building_geom)
    transform = geo_info['transform']

    # Get building bounding box
    minx, miny, maxx, maxy = building_shape.bounds

    # Convert geographic coords to pixel coords
    inv_transform = ~transform

    # Sample points within building polygon
    # Create a grid of points to check
    num_samples = 20
    x_samples = np.linspace(minx, maxx, num_samples)
    y_samples = np.linspace(miny, maxy, num_samples)

    flooded_points = 0
    total_points = 0

    for x in x_samples:
        for y in y_samples:
            point = Point(x, y)
            if building_shape.contains(point):
                # Convert to pixel coordinates
                col, row = ~transform * (x, y)
                col, row = int(col), int(row)

                # Check if within image bounds
                if 0 <= row < flood_mask.shape[0] and 0 <= col < flood_mask.shape[1]:
                    total_points += 1
                    if flood_mask[row, col] == 1:
                        flooded_points += 1

    if total_points == 0:
        return False, 0.0

    flood_percentage = (flooded_points / total_points) * 100

    # Consider building affected if >10% of sampled points are flooded
    is_affected = flood_percentage > 10

    return is_affected, flood_percentage

def analyze_affected_buildings(buildings_geojson, flood_mask, geo_info):
    """Identify which buildings are affected by flooding"""
    print(f"\nAnalyzing building-flood intersections...")

    affected_buildings = []

    for i, feature in enumerate(buildings_geojson["features"]):
        building_geom = feature["geometry"]
        props = feature["properties"]

        is_affected, flood_pct = check_building_flood_intersection(
            building_geom, flood_mask, geo_info
        )

        if is_affected:
            # Add flood impact to properties
            props["FLOOD_IMPACT_PCT"] = round(flood_pct, 2)
            affected_buildings.append(feature)

        if (i + 1) % 50 == 0:
            print(f"   Processed {i + 1} buildings...")

    print(f"✅ Analysis complete!")
    print(f"   Total buildings analyzed: {len(buildings_geojson['features'])}")
    print(f"   Buildings affected by flood: {len(affected_buildings)}")

    return {
        "type": "FeatureCollection",
        "features": affected_buildings
    }

def generate_report(affected_buildings, all_buildings, output_path):
    """Generate text report with statistics"""
    print(f"\nGenerating impact report...")

    total_buildings = len(all_buildings["features"])
    affected_count = len(affected_buildings["features"])

    if total_buildings == 0:
        print("⚠️  No buildings to report on")
        return

    affected_pct = (affected_count / total_buildings) * 100

    # Calculate affected area
    total_sqft = sum(f["properties"].get("SQFEET", 0) for f in all_buildings["features"])
    affected_sqft = sum(f["properties"].get("SQFEET", 0) for f in affected_buildings["features"])

    # Building types
    building_types = {}
    for feature in affected_buildings["features"]:
        btype = feature["properties"].get("STRUCT_TYP", "Unknown")
        building_types[btype] = building_types.get(btype, 0) + 1

    # States
    states = {}
    for feature in affected_buildings["features"]:
        state = feature["properties"].get("PROP_ST", "Unknown")
        states[state] = states.get(state, 0) + 1

    # Write report
    with open(output_path, "w") as f:
        f.write("=" * 70 + "\n")
        f.write("FLOOD IMPACT ASSESSMENT REPORT\n")
        f.write("=" * 70 + "\n\n")

        f.write("SUMMARY\n")
        f.write("-" * 70 + "\n")
        f.write(f"Total buildings in area: {total_buildings:,}\n")
        f.write(f"Buildings affected by flood: {affected_count:,} ({affected_pct:.1f}%)\n")
        f.write(f"Total building area: {total_sqft:,.0f} sqft\n")
        f.write(f"Affected building area: {affected_sqft:,.0f} sqft\n\n")

        if building_types:
            f.write("AFFECTED BUILDING TYPES\n")
            f.write("-" * 70 + "\n")
            for btype, count in sorted(building_types.items(), key=lambda x: x[1], reverse=True):
                f.write(f"  {btype}: {count} buildings\n")
            f.write("\n")

        if states:
            f.write("AFFECTED LOCATIONS\n")
            f.write("-" * 70 + "\n")
            for state, count in sorted(states.items(), key=lambda x: x[1], reverse=True):
                f.write(f"  {state}: {count} buildings\n")
            f.write("\n")

        f.write("TOP 10 MOST IMPACTED BUILDINGS\n")
        f.write("-" * 70 + "\n")

        sorted_buildings = sorted(
            affected_buildings["features"],
            key=lambda x: x["properties"].get("FLOOD_IMPACT_PCT", 0),
            reverse=True
        )[:10]

        for i, feature in enumerate(sorted_buildings, 1):
            props = feature["properties"]
            f.write(f"\n{i}. Building ID: {props.get('BUILD_ID')}\n")
            f.write(f"   Location: {props.get('PROP_CITY', 'N/A')}, {props.get('PROP_ST', 'N/A')}\n")
            f.write(f"   Type: {props.get('STRUCT_TYP', 'N/A')}\n")
            f.write(f"   Size: {props.get('SQFEET', 0):,.0f} sqft\n")
            f.write(f"   Flood Impact: {props.get('FLOOD_IMPACT_PCT', 0):.1f}%\n")

        f.write("\n" + "=" * 70 + "\n")

    print(f"✅ Report saved to: {output_path}")

def create_visualization(flood_mask, all_buildings, affected_buildings, geo_info, output_path):
    """Create visualization showing flood mask and affected buildings"""
    print(f"\nCreating visualization...")

    fig, ax = plt.subplots(figsize=(12, 10))

    # Show flood mask
    ax.imshow(flood_mask, cmap='Blues', alpha=0.5, extent=[
        geo_info['bounds'].left,
        geo_info['bounds'].right,
        geo_info['bounds'].bottom,
        geo_info['bounds'].top
    ])

    # Plot all buildings in gray
    for feature in all_buildings["features"]:
        geom = shape(feature["geometry"])
        if geom.geom_type == 'Polygon':
            x, y = geom.exterior.xy
            ax.fill(x, y, color='gray', alpha=0.3, edgecolor='black', linewidth=0.5)

    # Plot affected buildings in red
    for feature in affected_buildings["features"]:
        geom = shape(feature["geometry"])
        if geom.geom_type == 'Polygon':
            x, y = geom.exterior.xy
            ax.fill(x, y, color='red', alpha=0.7, edgecolor='darkred', linewidth=1)

    ax.set_xlabel('Longitude')
    ax.set_ylabel('Latitude')
    ax.set_title('Flood Impact on Buildings', fontsize=14, fontweight='bold')

    # Legend
    flood_patch = mpatches.Patch(color='blue', alpha=0.5, label='Flood Area')
    unaffected_patch = mpatches.Patch(color='gray', alpha=0.3, label='Unaffected Buildings')
    affected_patch = mpatches.Patch(color='red', alpha=0.7, label='Affected Buildings')
    ax.legend(handles=[flood_patch, unaffected_patch, affected_patch], loc='upper right')

    plt.tight_layout()
    plt.savefig(output_path, dpi=300, bbox_inches='tight')
    print(f"✅ Visualization saved to: {output_path}")
    plt.close()

def main():
    print("=" * 70)
    print("FLOOD-BUILDING OVERLAY ANALYSIS")
    print("=" * 70)

    # File paths (adjust based on current directory)
    geotiff_path = "sentinel2_output.tif"
    flood_mask_path = "flood_mask.webp"

    # Check if files exist
    if not os.path.exists(geotiff_path):
        print(f"\n❌ Georeferenced image not found: {geotiff_path}")
        print("Please ensure the Sentinel-2 image is available")
        return

    if not os.path.exists(flood_mask_path):
        print(f"\n❌ Flood mask not found: {flood_mask_path}")
        print("Please run flood segmentation first (test_prithvi.py)")
        return

    # Step 1: Load flood mask
    flood_mask = load_flood_mask(flood_mask_path)

    # Step 2: Get geographic bounds
    geo_info = get_image_bounds(geotiff_path)

    # Step 3: Query buildings in area
    all_buildings = query_buildings_in_area(geo_info['bounds'])

    if len(all_buildings["features"]) == 0:
        print("\n⚠️  No buildings found in this area - analysis cannot proceed")
        return

    # Step 4: Analyze which buildings are affected
    affected_buildings = analyze_affected_buildings(all_buildings, flood_mask, geo_info)

    # Step 5: Save results
    output_geojson = "affected_buildings.geojson"
    with open(output_geojson, "w") as f:
        json.dump(affected_buildings, f, indent=2)
    print(f"\n✅ Affected buildings saved to: {output_geojson}")

    # Step 6: Generate report
    report_path = "flood_impact_report.txt"
    generate_report(affected_buildings, all_buildings, report_path)

    # Step 7: Create visualization
    viz_path = "flood_building_overlay.png"
    create_visualization(flood_mask, all_buildings, affected_buildings, geo_info, viz_path)

    print("\n" + "=" * 70)
    print("✅ ANALYSIS COMPLETE!")
    print("=" * 70)
    print("\nOutput files:")
    print(f"  1. {output_geojson} - Affected buildings (GeoJSON)")
    print(f"  2. {report_path} - Impact report (text)")
    print(f"  3. {viz_path} - Visualization (PNG)")
    print("\n")

if __name__ == "__main__":
    main()
