"""
NYC Manhattan Flood Analysis - Complete Pipeline

This script performs a complete flood impact analysis for Manhattan, NYC:
1. Fetch Sentinel-2 imagery from Sentinel Hub
2. Run Prithvi flood segmentation
3. Query USA Structures for buildings
4. Overlay analysis to identify affected buildings

Requirements:
    pip install requests pillow rasterio shapely numpy matplotlib gradio_client

Environment Variables:
    SENTINEL_HUB_CLIENT_ID - Your Sentinel Hub OAuth client ID
    SENTINEL_HUB_CLIENT_SECRET - Your Sentinel Hub OAuth client secret

Usage:
    python nyc_manhattan_flood_analysis.py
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

# Load environment variables from .env file
load_dotenv()

# San Luis, Arizona - Region with 327 buildings
# Using pre-downloaded Arizona building data
MANHATTAN_BBOX = {
    'west': -114.7850,  # Longitude
    'south': 32.4620,   # Latitude
    'east': -114.7351,  # Longitude
    'north': 32.5050    # Latitude (~5km x 5km area)
}

# Image resolution (meters per pixel)
RESOLUTION = 10  # Sentinel-2 resolution

class ManhattanFloodAnalysis:
    def __init__(self, bbox=MANHATTAN_BBOX):
        self.bbox = bbox
        self.access_token = None
        self.sentinel_image_path = None
        self.flood_mask_path = None
        self.buildings_data = None

    def step1_authenticate_sentinel_hub(self):
        """Authenticate with Sentinel Hub OAuth"""
        print("\n" + "="*70)
        print("STEP 1: Authenticate with Sentinel Hub")
        print("="*70)

        client_id = os.getenv('SENTINEL_HUB_CLIENT_ID')
        client_secret = os.getenv('SENTINEL_HUB_CLIENT_SECRET')

        if not client_id or not client_secret:
            print("\n⚠️  Sentinel Hub credentials not found!")
            print("\nTo get credentials:")
            print("1. Sign up at: https://www.sentinel-hub.com/")
            print("2. Create OAuth client in dashboard")
            print("3. Set environment variables in .env file")
            print("\n⚠️  SKIPPING: Will use sample image instead")
            return False

        print("\nAuthenticating with Sentinel Hub...")
        print(f"   Client ID: {client_id[:10]}...")

        token_url = "https://services.sentinel-hub.com/auth/realms/main/protocol/openid-connect/token"

        headers = {
            'Content-Type': 'application/x-www-form-urlencoded'
        }

        data = {
            'grant_type': 'client_credentials',
            'client_id': client_id,
            'client_secret': client_secret
        }

        try:
            response = requests.post(token_url, headers=headers, data=data, timeout=10)
            response.raise_for_status()
            token_data = response.json()
            self.access_token = token_data['access_token']
            print("✅ Authentication successful!")
            print(f"   Token expires in: {token_data.get('expires_in', 'unknown')} seconds")
            return True
        except Exception as e:
            print(f"❌ Authentication failed: {e}")
            if hasattr(e, 'response') and e.response:
                print(f"   Response: {e.response.text}")
            return False

    def step2_fetch_sentinel_imagery(self):
        """Fetch Sentinel-2 imagery for Manhattan"""
        print("\n" + "="*70)
        print("STEP 2: Fetch Sentinel-2 Imagery")
        print("="*70)

        if not self.access_token:
            print("\n⚠️  No access token - skipping Sentinel Hub fetch")
            print("Using existing imagery if available...")

            # Check for existing image
            if os.path.exists("az_sentinel2.tif"):
                self.sentinel_image_path = "az_sentinel2.tif"
                print("✅ Found existing image: az_sentinel2.tif")
                return True
            else:
                print("❌ No existing image found")
                return False

        print(f"\nFetching imagery for Houston, TX:")
        print(f"  West: {self.bbox['west']}")
        print(f"  South: {self.bbox['south']}")
        print(f"  East: {self.bbox['east']}")
        print(f"  North: {self.bbox['north']}")

        # Use fixed 512x512 for consistency with Prithvi
        width = 512
        height = 512

        print(f"  Image size: {width}x{height} pixels")

        # Get recent date (last 60 days for better cloud coverage)
        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        time_from = start_date.strftime("%Y-%m-%dT00:00:00Z")
        time_to = end_date.strftime("%Y-%m-%dT23:59:59Z")

        print(f"  Date range: {start_date.strftime('%Y-%m-%d')} to {end_date.strftime('%Y-%m-%d')}")

        # Evalscript to extract Prithvi bands (Blue, Green, Red, NIR, SWIR1, SWIR2)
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
                    "bbox": [
                        self.bbox['west'],
                        self.bbox['south'],
                        self.bbox['east'],
                        self.bbox['north']
                    ],
                    "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}
                },
                "data": [{
                    "type": "sentinel-2-l1c",
                    "dataFilter": {
                        "timeRange": {
                            "from": time_from,
                            "to": time_to
                        }
                    }
                }]
            },
            "output": {
                "width": width,
                "height": height,
                "responses": [{
                    "identifier": "default",
                    "format": {"type": "image/tiff"}
                }]
            },
            "evalscript": evalscript
        }

        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json"
        }

        api_url = "https://services.sentinel-hub.com/api/v1/process"

        try:
            print("\nSending request to Sentinel Hub...")
            response = requests.post(api_url, headers=headers, json=request_payload, timeout=60)
            response.raise_for_status()

            # Save the TIFF file directly
            output_path = "az_sentinel2.tif"
            with open(output_path, "wb") as f:
                f.write(response.content)

            file_size = os.path.getsize(output_path) / 1024  # KB
            print(f"✅ Imagery saved to: {output_path} ({file_size:.1f} KB)")

            self.sentinel_image_path = output_path
            return True

        except Exception as e:
            print(f"❌ Failed to fetch imagery: {e}")
            if hasattr(e, 'response') and e.response is not None:
                print(f"   Response: {e.response.text}")
            return False

    def step3_run_prithvi_segmentation(self):
        """Run Prithvi flood segmentation on the imagery"""
        print("\n" + "="*70)
        print("STEP 3: Run Prithvi Flood Segmentation")
        print("="*70)

        if not self.sentinel_image_path or not os.path.exists(self.sentinel_image_path):
            print("❌ No Sentinel imagery available")
            return False

        print(f"\nProcessing image: {self.sentinel_image_path}")
        print("Connecting to Prithvi HuggingFace Space...")

        try:
            client = Client("ibm-nasa-geospatial/Prithvi-EO-2.0-Sen1Floods11-demo")
            print("✅ Connected to Prithvi API")

            print("\nRunning flood segmentation (this may take 1-2 minutes)...")
            result = client.predict(
                data_file=handle_file(self.sentinel_image_path),
                api_name="/partial"
            )

            print("✅ Segmentation complete!")

            # Save outputs (original, mask, overlay)
            if isinstance(result, tuple) and len(result) == 3:
                import shutil

                output_names = [
                    "az_original.webp",
                    "az_flood_mask.webp",
                    "az_overlay.webp"
                ]

                for temp_path, name in zip(result, output_names):
                    if os.path.exists(temp_path):
                        shutil.copy(temp_path, name)
                        print(f"✅ Saved: {name}")

                self.flood_mask_path = "az_flood_mask.webp"
                return True
            else:
                print("⚠️  Unexpected result format")
                return False

        except Exception as e:
            print(f"❌ Segmentation failed: {e}")
            return False

    def step4_query_usa_structures(self):
        """Load pre-downloaded Arizona building data"""
        print("\n" + "="*70)
        print("STEP 4: Load Arizona Building Data")
        print("="*70)

        buildings_file = "arizona_buildings.geojson"

        print(f"\nLoading pre-downloaded buildings from {buildings_file}...")

        try:
            with open(buildings_file, 'r') as f:
                all_buildings = json.load(f)

            print(f"✅ Loaded {len(all_buildings.get('features', []))} total buildings")

            # Filter to bounding box
            print(f"\nFiltering to bounding box:")
            print(f"  Lat: {self.bbox['south']:.4f} to {self.bbox['north']:.4f}")
            print(f"  Lon: {self.bbox['west']:.4f} to {self.bbox['east']:.4f}")

            filtered_features = []
            for feature in all_buildings.get('features', []):
                props = feature['properties']
                lat = props.get('LATITUDE')
                lon = props.get('LONGITUDE')

                if lat and lon:
                    if (self.bbox['south'] <= lat <= self.bbox['north'] and
                        self.bbox['west'] <= lon <= self.bbox['east']):
                        filtered_features.append(feature)

            self.buildings_data = {
                "type": "FeatureCollection",
                "features": filtered_features
            }

            if len(filtered_features) > 0:
                print(f"✅ Found {len(filtered_features)} buildings in bbox")

                total_sqft = sum(
                    f["properties"].get("SQFEET", 0)
                    for f in filtered_features
                )
                print(f"   Total area: {total_sqft:,.0f} sqft")

                # Save filtered buildings
                with open("az_buildings_filtered.geojson", "w") as f:
                    json.dump(self.buildings_data, f, indent=2)
                print(f"✅ Saved filtered: az_buildings_filtered.geojson")

                return True
            else:
                print("⚠️  No buildings found in bounding box")
                return False

        except FileNotFoundError:
            print(f"❌ File not found: {buildings_file}")
            return False
        except Exception as e:
            print(f"❌ Failed to load buildings: {e}")
            return False

    def step5_overlay_analysis(self):
        """Analyze which buildings are affected by flooding"""
        print("\n" + "="*70)
        print("STEP 5: Overlay Analysis - Find Affected Buildings")
        print("="*70)

        if not self.flood_mask_path or not os.path.exists(self.flood_mask_path):
            print("❌ No flood mask available")
            return False

        if not self.buildings_data or len(self.buildings_data.get("features", [])) == 0:
            print("❌ No buildings data available")
            return False

        # Load flood mask
        print(f"\nLoading flood mask: {self.flood_mask_path}")
        flood_img = Image.open(self.flood_mask_path)
        flood_array = np.array(flood_img)

        if len(flood_array.shape) == 3:
            flood_array = np.mean(flood_array, axis=2)

        threshold = np.max(flood_array) * 0.5
        flood_mask = (flood_array > threshold).astype(np.uint8)

        flood_pixels = np.sum(flood_mask)
        total_pixels = flood_mask.size
        flood_pct = (flood_pixels / total_pixels) * 100

        print(f"✅ Flood mask loaded: {flood_array.shape}")
        print(f"   Flood coverage: {flood_pct:.2f}%")

        # Load georeference info
        print(f"\nLoading georeference from: {self.sentinel_image_path}")
        with rasterio.open(self.sentinel_image_path) as src:
            transform = src.transform
            bounds = src.bounds

        print(f"✅ Georeference loaded")

        # Analyze each building
        print(f"\nAnalyzing {len(self.buildings_data['features'])} buildings...")

        affected_buildings = []

        for i, feature in enumerate(self.buildings_data["features"]):
            geom = shape(feature["geometry"])
            props = feature["properties"]

            # Sample points in building polygon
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
                        # Convert geo coords to pixel coords
                        col, row = ~transform * (x, y)
                        col, row = int(col), int(row)

                        if 0 <= row < flood_mask.shape[0] and 0 <= col < flood_mask.shape[1]:
                            total_points += 1
                            if flood_mask[row, col] == 1:
                                flooded_points += 1

            if total_points > 0:
                flood_impact_pct = (flooded_points / total_points) * 100

                if flood_impact_pct > 10:  # >10% flooded = affected
                    props["FLOOD_IMPACT_PCT"] = round(flood_impact_pct, 2)
                    affected_buildings.append(feature)

            if (i + 1) % 100 == 0:
                print(f"   Processed {i + 1} buildings...")

        print(f"\n✅ Analysis complete!")
        print(f"   Total buildings: {len(self.buildings_data['features'])}")
        print(f"   Affected buildings: {len(affected_buildings)}")

        # Save results
        affected_data = {
            "type": "FeatureCollection",
            "features": affected_buildings
        }

        with open("az_affected_buildings.geojson", "w") as f:
            json.dump(affected_data, f, indent=2)
        print(f"✅ Saved: az_affected_buildings.geojson")

        # Generate report
        self._generate_report(affected_buildings)

        # Create visualization
        self._create_visualization(flood_mask, transform, bounds, affected_buildings)

        return True

    def _generate_report(self, affected_buildings):
        """Generate impact report"""
        print("\nGenerating impact report...")

        total_buildings = len(self.buildings_data["features"])
        affected_count = len(affected_buildings)

        if total_buildings == 0:
            return

        affected_pct = (affected_count / total_buildings) * 100

        total_sqft = sum(f["properties"].get("SQFEET", 0) for f in self.buildings_data["features"])
        affected_sqft = sum(f["properties"].get("SQFEET", 0) for f in affected_buildings)

        with open("az_flood_report.txt", "w") as f:
            f.write("="*70 + "\n")
            f.write("ARIZONA FLOOD IMPACT ASSESSMENT\n")
            f.write("="*70 + "\n\n")

            f.write("SUMMARY\n")
            f.write("-"*70 + "\n")
            f.write(f"Analysis Area: San Luis, Arizona\n")
            f.write(f"Total buildings: {total_buildings:,}\n")
            f.write(f"Affected buildings: {affected_count:,} ({affected_pct:.1f}%)\n")
            f.write(f"Total area: {total_sqft:,.0f} sqft\n")
            f.write(f"Affected area: {affected_sqft:,.0f} sqft\n\n")

            if affected_count > 0:
                f.write("TOP 10 MOST IMPACTED BUILDINGS\n")
                f.write("-"*70 + "\n")

                sorted_buildings = sorted(
                    affected_buildings,
                    key=lambda x: x["properties"].get("FLOOD_IMPACT_PCT", 0),
                    reverse=True
                )[:10]

                for i, feature in enumerate(sorted_buildings, 1):
                    props = feature["properties"]
                    f.write(f"\n{i}. Building ID: {props.get('BUILD_ID')}\n")
                    f.write(f"   Address: {props.get('PROP_ADDR', 'N/A')}\n")
                    f.write(f"   City: {props.get('PROP_CITY', 'N/A')}\n")
                    f.write(f"   Size: {props.get('SQFEET', 0):,.0f} sqft\n")
                    f.write(f"   Flood Impact: {props.get('FLOOD_IMPACT_PCT', 0):.1f}%\n")

            f.write("\n" + "="*70 + "\n")

        print("✅ Saved: az_flood_report.txt")

    def _create_visualization(self, flood_mask, transform, bounds, affected_buildings):
        """Create visualization map"""
        print("\nCreating visualization...")

        fig, ax = plt.subplots(figsize=(14, 12))

        # Show flood mask
        ax.imshow(flood_mask, cmap='Blues', alpha=0.5, extent=[
            bounds.left, bounds.right, bounds.bottom, bounds.top
        ])

        # Plot all buildings in gray
        for feature in self.buildings_data["features"]:
            geom = shape(feature["geometry"])
            if geom.geom_type == 'Polygon':
                x, y = geom.exterior.xy
                ax.fill(x, y, color='gray', alpha=0.3, edgecolor='black', linewidth=0.3)

        # Plot affected buildings in red
        for feature in affected_buildings:
            geom = shape(feature["geometry"])
            if geom.geom_type == 'Polygon':
                x, y = geom.exterior.xy
                ax.fill(x, y, color='red', alpha=0.7, edgecolor='darkred', linewidth=1)

        ax.set_xlabel('Longitude', fontsize=12)
        ax.set_ylabel('Latitude', fontsize=12)
        ax.set_title('Arizona Flood Impact Analysis', fontsize=16, fontweight='bold')

        # Legend
        flood_patch = mpatches.Patch(color='blue', alpha=0.5, label='Flood Area')
        unaffected_patch = mpatches.Patch(color='gray', alpha=0.3, label='Unaffected Buildings')
        affected_patch = mpatches.Patch(color='red', alpha=0.7, label='Affected Buildings')
        ax.legend(handles=[flood_patch, unaffected_patch, affected_patch],
                 loc='upper right', fontsize=10)

        plt.tight_layout()
        plt.savefig("az_flood_visualization.png", dpi=300, bbox_inches='tight')
        print("✅ Saved: az_flood_visualization.png")
        plt.close()

    def run_full_pipeline(self):
        """Run the complete analysis pipeline"""
        print("\n" + "="*70)
        print("ARIZONA FLOOD ANALYSIS - FULL PIPELINE")
        print("="*70)

        start_time = time.time()

        # Step 1: Authenticate
        auth_success = self.step1_authenticate_sentinel_hub()

        # Step 2: Fetch imagery
        imagery_success = self.step2_fetch_sentinel_imagery()
        if not imagery_success:
            print("\n❌ PIPELINE FAILED: Could not obtain Sentinel imagery")
            return False

        # Step 3: Run segmentation
        seg_success = self.step3_run_prithvi_segmentation()
        if not seg_success:
            print("\n❌ PIPELINE FAILED: Flood segmentation failed")
            return False

        # Step 4: Query buildings
        buildings_success = self.step4_query_usa_structures()
        if not buildings_success:
            print("\n❌ PIPELINE FAILED: Could not fetch building data")
            return False

        # Step 5: Overlay analysis
        analysis_success = self.step5_overlay_analysis()
        if not analysis_success:
            print("\n❌ PIPELINE FAILED: Overlay analysis failed")
            return False

        elapsed = time.time() - start_time

        print("\n" + "="*70)
        print("✅ PIPELINE COMPLETE!")
        print("="*70)
        print(f"\nTotal time: {elapsed:.1f} seconds")
        print("\nOutput files:")
        print("  1. az_sentinel2.tif - Satellite imagery")
        print("  2. az_flood_mask.webp - Flood segmentation")
        print("  3. az_buildings_filtered.geojson - Buildings in area")
        print("  4. az_affected_buildings.geojson - Affected buildings")
        print("  5. az_flood_report.txt - Impact report")
        print("  6. az_flood_visualization.png - Map visualization")
        print("\n")

        return True

def main():
    # Create analyzer instance for Arizona
    analyzer = ManhattanFloodAnalysis()

    # Run full pipeline
    analyzer.run_full_pipeline()

if __name__ == "__main__":
    main()
