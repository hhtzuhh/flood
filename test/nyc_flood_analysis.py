"""
NYC Manhattan Flood Analysis Pipeline

Complete pipeline for flood impact analysis:
1. Fetch Sentinel-2 imagery for Manhattan
2. Run Prithvi flood segmentation
3. Load NYC building data
4. Overlay analysis - identify affected buildings
5. Generate visualizations and reports

Requirements:
    pip install requests pillow rasterio shapely numpy matplotlib gradio_client python-dotenv

Usage:
    python nyc_flood_analysis.py
"""

import os
import json
import time
import requests
import numpy as np
from PIL import Image
import rasterio
from rasterio.transform import from_bounds
from shapely.geometry import Point, shape
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from datetime import datetime, timedelta
from gradio_client import Client, handle_file
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Manhattan bounding box
MANHATTAN_BBOX = {
    'west': -74.02,
    'south': 40.70,
    'east': -73.91,
    'north': 40.88
}

class NYCFloodAnalysis:
    def __init__(self, bbox=MANHATTAN_BBOX):
        self.bbox = bbox
        self.access_token = None
        self.sentinel_image_path = None
        self.flood_mask_path = None
        self.buildings_data = None

    def step1_authenticate_sentinel_hub(self):
        """Authenticate with Sentinel Hub"""
        print("\n" + "="*70)
        print("STEP 1: Authenticate with Sentinel Hub")
        print("="*70)

        client_id = os.getenv('SENTINEL_HUB_CLIENT_ID')
        client_secret = os.getenv('SENTINEL_HUB_CLIENT_SECRET')

        if not client_id or not client_secret:
            print("\n⚠️  No Sentinel Hub credentials")
            print("   Will skip imagery fetch if no existing image found")
            return False

        print("\nAuthenticating...")
        token_url = "https://services.sentinel-hub.com/auth/realms/main/protocol/openid-connect/token"

        headers = {'Content-Type': 'application/x-www-form-urlencoded'}
        data = {
            'grant_type': 'client_credentials',
            'client_id': client_id,
            'client_secret': client_secret
        }

        try:
            response = requests.post(token_url, headers=headers, data=data, timeout=10)
            response.raise_for_status()
            self.access_token = response.json()['access_token']
            print("✅ Authenticated successfully!")
            return True
        except Exception as e:
            print(f"❌ Authentication failed: {e}")
            return False

    def step2_fetch_sentinel_imagery(self):
        """Fetch Sentinel-2 imagery for Manhattan"""
        print("\n" + "="*70)
        print("STEP 2: Fetch Sentinel-2 Imagery")
        print("="*70)

        # Check for existing image first
        if os.path.exists("nyc_sentinel2.tif"):
            self.sentinel_image_path = "nyc_sentinel2.tif"
            print("✅ Found existing image: nyc_sentinel2.tif")
            return True

        if not self.access_token:
            print("❌ No access token and no existing image")
            return False

        print(f"\nFetching imagery for Manhattan:")
        print(f"  Bbox: {self.bbox['west']}, {self.bbox['south']}, {self.bbox['east']}, {self.bbox['north']}")

        # Get recent imagery (last 60 days)
        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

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

        request_payload = {
            "input": {
                "bounds": {
                    "bbox": [self.bbox['west'], self.bbox['south'], self.bbox['east'], self.bbox['north']],
                    "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}
                },
                "data": [{
                    "type": "sentinel-2-l1c",
                    "dataFilter": {
                        "timeRange": {
                            "from": start_date.strftime("%Y-%m-%dT00:00:00Z"),
                            "to": end_date.strftime("%Y-%m-%dT23:59:59Z")
                        }
                    }
                }]
            },
            "output": {
                "width": 512,
                "height": 512,
                "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}]
            },
            "evalscript": evalscript
        }

        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json"
        }

        try:
            print("\nSending request to Sentinel Hub...")
            response = requests.post(
                "https://services.sentinel-hub.com/api/v1/process",
                headers=headers,
                json=request_payload,
                timeout=60
            )
            response.raise_for_status()

            output_path = "nyc_sentinel2.tif"
            with open(output_path, "wb") as f:
                f.write(response.content)

            print(f"✅ Imagery saved: {output_path} ({os.path.getsize(output_path)/1024:.1f} KB)")
            self.sentinel_image_path = output_path
            return True

        except Exception as e:
            print(f"❌ Failed to fetch imagery: {e}")
            return False

    def step3_run_prithvi_segmentation(self):
        """Run Prithvi flood segmentation"""
        print("\n" + "="*70)
        print("STEP 3: Run Prithvi Flood Segmentation")
        print("="*70)

        if not self.sentinel_image_path or not os.path.exists(self.sentinel_image_path):
            print("❌ No Sentinel imagery available")
            return False

        print(f"\nProcessing: {self.sentinel_image_path}")
        print("Connecting to Prithvi HuggingFace Space...")

        try:
            client = Client("ibm-nasa-geospatial/Prithvi-EO-2.0-Sen1Floods11-demo")
            print("✅ Connected to Prithvi API")

            print("\nRunning flood segmentation (may take 1-2 minutes)...")
            result = client.predict(
                data_file=handle_file(self.sentinel_image_path),
                api_name="/partial"
            )

            print("✅ Segmentation complete!")

            if isinstance(result, tuple) and len(result) == 3:
                import shutil
                output_names = ["nyc_original.webp", "nyc_flood_mask.webp", "nyc_overlay.webp"]

                for temp_path, name in zip(result, output_names):
                    if os.path.exists(temp_path):
                        shutil.copy(temp_path, name)
                        print(f"✅ Saved: {name}")

                self.flood_mask_path = "nyc_flood_mask.webp"
                return True
            else:
                print("⚠️  Unexpected result format")
                return False

        except Exception as e:
            print(f"❌ Segmentation failed: {e}")
            return False

    def step4_load_buildings(self):
        """Load NYC building data"""
        print("\n" + "="*70)
        print("STEP 4: Load NYC Building Data")
        print("="*70)

        buildings_file = "nyc_buildings.geojson"

        if not os.path.exists(buildings_file):
            print(f"❌ File not found: {buildings_file}")
            return False

        print(f"\nLoading buildings from {buildings_file}...")

        try:
            with open(buildings_file, 'r') as f:
                self.buildings_data = json.load(f)

            count = len(self.buildings_data.get('features', []))
            print(f"✅ Loaded {count:,} buildings")

            total_sqft = sum(
                f.get("properties", {}).get("SQFEET", 0)
                for f in self.buildings_data.get('features', [])
            )
            print(f"   Total area: {total_sqft:,.0f} sqft")

            return True

        except Exception as e:
            print(f"❌ Failed to load buildings: {e}")
            return False

    def step5_overlay_analysis(self):
        """Analyze which buildings are affected by flooding"""
        print("\n" + "="*70)
        print("STEP 5: Overlay Analysis")
        print("="*70)

        if not self.flood_mask_path or not os.path.exists(self.flood_mask_path):
            print("❌ No flood mask available")
            return False

        if not self.buildings_data:
            print("❌ No buildings data available")
            return False

        # Load flood mask
        print(f"\nLoading flood mask...")
        flood_img = Image.open(self.flood_mask_path)
        flood_array = np.array(flood_img)

        if len(flood_array.shape) == 3:
            flood_array = np.mean(flood_array, axis=2)

        threshold = np.max(flood_array) * 0.5
        flood_mask = (flood_array > threshold).astype(np.uint8)

        flood_pct = (np.sum(flood_mask) / flood_mask.size) * 100
        print(f"✅ Flood coverage: {flood_pct:.2f}%")

        # Load georeference
        with rasterio.open(self.sentinel_image_path) as src:
            transform = src.transform
            bounds = src.bounds

        print(f"\nAnalyzing {len(self.buildings_data['features']):,} buildings...")

        affected_buildings = []

        for i, feature in enumerate(self.buildings_data["features"]):
            geom = shape(feature["geometry"])
            props = feature["properties"]

            # Sample points in building
            minx, miny, maxx, maxy = geom.bounds

            num_samples = 10
            x_samples = np.linspace(minx, maxx, num_samples)
            y_samples = np.linspace(miny, maxy, num_samples)

            flooded_points = 0
            total_points = 0

            for x in x_samples:
                for y in y_samples:
                    point = Point(x, y)
                    if geom.contains(point):
                        col, row = ~transform * (x, y)
                        col, row = int(col), int(row)

                        if 0 <= row < flood_mask.shape[0] and 0 <= col < flood_mask.shape[1]:
                            total_points += 1
                            if flood_mask[row, col] == 1:
                                flooded_points += 1

            if total_points > 0:
                flood_impact_pct = (flooded_points / total_points) * 100

                if flood_impact_pct > 10:  # >10% flooded
                    props["FLOOD_IMPACT_PCT"] = round(flood_impact_pct, 2)
                    affected_buildings.append(feature)

            if (i + 1) % 1000 == 0:
                print(f"   Processed {i + 1:,} buildings...")

        print(f"\n✅ Analysis complete!")
        print(f"   Affected buildings: {len(affected_buildings):,}")

        # Save results
        affected_data = {
            "type": "FeatureCollection",
            "features": affected_buildings
        }

        with open("nyc_affected_buildings.geojson", "w") as f:
            json.dump(affected_data, f, indent=2)
        print(f"✅ Saved: nyc_affected_buildings.geojson")

        # Generate report
        self._generate_report(affected_buildings)

        # Create visualizations
        self._create_building_visualization()
        self._create_flood_visualization(flood_mask, transform, bounds, affected_buildings)

        return True

    def _generate_report(self, affected_buildings):
        """Generate impact report"""
        print("\nGenerating report...")

        total_buildings = len(self.buildings_data["features"])
        affected_count = len(affected_buildings)
        affected_pct = (affected_count / total_buildings * 100) if total_buildings > 0 else 0

        total_sqft = sum(f.get("properties", {}).get("SQFEET", 0) for f in self.buildings_data["features"])
        affected_sqft = sum(f.get("properties", {}).get("SQFEET", 0) for f in affected_buildings)

        with open("nyc_flood_report.txt", "w") as f:
            f.write("="*70 + "\n")
            f.write("NYC MANHATTAN FLOOD IMPACT ASSESSMENT\n")
            f.write("="*70 + "\n\n")

            f.write("SUMMARY\n")
            f.write("-"*70 + "\n")
            f.write(f"Analysis Area: Manhattan, New York City\n")
            f.write(f"Total buildings: {total_buildings:,}\n")
            f.write(f"Affected buildings: {affected_count:,} ({affected_pct:.1f}%)\n")
            f.write(f"Total area: {total_sqft:,.0f} sqft\n")
            f.write(f"Affected area: {affected_sqft:,.0f} sqft\n\n")

            if affected_count > 0:
                f.write("TOP 10 MOST IMPACTED BUILDINGS\n")
                f.write("-"*70 + "\n")

                sorted_buildings = sorted(
                    affected_buildings,
                    key=lambda x: x.get("properties", {}).get("FLOOD_IMPACT_PCT", 0),
                    reverse=True
                )[:10]

                for i, feature in enumerate(sorted_buildings, 1):
                    props = feature.get("properties", {})
                    f.write(f"\n{i}. Building ID: {props.get('BUILD_ID')}\n")
                    f.write(f"   Address: {props.get('PROP_ADDR', 'N/A')}\n")
                    f.write(f"   City: {props.get('PROP_CITY', 'N/A')}\n")
                    f.write(f"   Size: {props.get('SQFEET', 0):,.0f} sqft\n")
                    f.write(f"   Flood Impact: {props.get('FLOOD_IMPACT_PCT', 0):.1f}%\n")

            f.write("\n" + "="*70 + "\n")

        print("✅ Saved: nyc_flood_report.txt")

    def _create_building_visualization(self):
        """Create visualization of all buildings"""
        print("\nCreating building visualization...")

        fig, ax = plt.subplots(figsize=(12, 16))

        # Plot all buildings
        for feature in self.buildings_data["features"]:
            geom = shape(feature["geometry"])
            if geom.geom_type == 'Polygon':
                x, y = geom.exterior.xy
                ax.fill(x, y, color='gray', alpha=0.5, edgecolor='black', linewidth=0.1)
            elif geom.geom_type == 'MultiPolygon':
                for poly in geom.geoms:
                    x, y = poly.exterior.xy
                    ax.fill(x, y, color='gray', alpha=0.5, edgecolor='black', linewidth=0.1)

        ax.set_xlabel('Longitude', fontsize=12)
        ax.set_ylabel('Latitude', fontsize=12)
        ax.set_title('NYC Manhattan - All Buildings', fontsize=16, fontweight='bold')
        ax.set_aspect('equal')

        plt.tight_layout()
        plt.savefig("nyc_buildings_visualization.png", dpi=300, bbox_inches='tight')
        print("✅ Saved: nyc_buildings_visualization.png")
        plt.close()

    def _create_flood_visualization(self, flood_mask, transform, bounds, affected_buildings):
        """Create flood impact visualization"""
        print("\nCreating flood impact visualization...")

        fig, ax = plt.subplots(figsize=(12, 16))

        # Show flood mask
        ax.imshow(flood_mask, cmap='Blues', alpha=0.5, extent=[
            bounds.left, bounds.right, bounds.bottom, bounds.top
        ])

        # Plot all buildings in gray
        for feature in self.buildings_data["features"]:
            geom = shape(feature["geometry"])
            if geom.geom_type == 'Polygon':
                x, y = geom.exterior.xy
                ax.fill(x, y, color='gray', alpha=0.3, edgecolor='black', linewidth=0.1)
            elif geom.geom_type == 'MultiPolygon':
                for poly in geom.geoms:
                    x, y = poly.exterior.xy
                    ax.fill(x, y, color='gray', alpha=0.3, edgecolor='black', linewidth=0.1)

        # Plot affected buildings in red
        for feature in affected_buildings:
            geom = shape(feature["geometry"])
            if geom.geom_type == 'Polygon':
                x, y = geom.exterior.xy
                ax.fill(x, y, color='red', alpha=0.7, edgecolor='darkred', linewidth=0.5)
            elif geom.geom_type == 'MultiPolygon':
                for poly in geom.geoms:
                    x, y = poly.exterior.xy
                    ax.fill(x, y, color='red', alpha=0.7, edgecolor='darkred', linewidth=0.5)

        ax.set_xlabel('Longitude', fontsize=12)
        ax.set_ylabel('Latitude', fontsize=12)
        ax.set_title('NYC Manhattan - Flood Impact Analysis', fontsize=16, fontweight='bold')

        # Legend
        flood_patch = mpatches.Patch(color='blue', alpha=0.5, label='Flood Area')
        unaffected_patch = mpatches.Patch(color='gray', alpha=0.3, label='Unaffected Buildings')
        affected_patch = mpatches.Patch(color='red', alpha=0.7, label='Affected Buildings')
        ax.legend(handles=[flood_patch, unaffected_patch, affected_patch], loc='upper right', fontsize=10)

        plt.tight_layout()
        plt.savefig("nyc_flood_impact_visualization.png", dpi=300, bbox_inches='tight')
        print("✅ Saved: nyc_flood_impact_visualization.png")
        plt.close()

    def run_full_pipeline(self):
        """Run the complete analysis pipeline"""
        print("\n" + "="*70)
        print("NYC MANHATTAN FLOOD ANALYSIS - FULL PIPELINE")
        print("="*70)

        start_time = time.time()

        # Step 1: Authenticate
        self.step1_authenticate_sentinel_hub()

        # Step 2: Fetch imagery
        if not self.step2_fetch_sentinel_imagery():
            print("\n❌ PIPELINE FAILED: Could not obtain Sentinel imagery")
            return False

        # Step 3: Run segmentation
        if not self.step3_run_prithvi_segmentation():
            print("\n❌ PIPELINE FAILED: Flood segmentation failed")
            return False

        # Step 4: Load buildings
        if not self.step4_load_buildings():
            print("\n❌ PIPELINE FAILED: Could not load building data")
            return False

        # Step 5: Overlay analysis
        if not self.step5_overlay_analysis():
            print("\n❌ PIPELINE FAILED: Overlay analysis failed")
            return False

        elapsed = time.time() - start_time

        print("\n" + "="*70)
        print("✅ PIPELINE COMPLETE!")
        print("="*70)
        print(f"\nTotal time: {elapsed:.1f} seconds")
        print("\nOutput files:")
        print("  1. nyc_sentinel2.tif - Satellite imagery")
        print("  2. nyc_flood_mask.webp - Flood segmentation")
        print("  3. nyc_affected_buildings.geojson - Affected buildings")
        print("  4. nyc_flood_report.txt - Impact report")
        print("  5. nyc_buildings_visualization.png - All buildings map")
        print("  6. nyc_flood_impact_visualization.png - Flood impact map")
        print("\n")

        return True


def main():
    analyzer = NYCFloodAnalysis()
    analyzer.run_full_pipeline()


if __name__ == "__main__":
    main()
