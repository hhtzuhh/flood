# Validation Plan - Test Before Building

## Goal
Validate each component works independently before building the full system.

---

## Test 1: USA Structures API
**Question:** Can we query building footprints via REST API, or do we need to download the full dataset?

**Test Command:**
```bash
curl -s "https://services.arcgis.com/P3ePLMYs2RVChkJx/arcgis/rest/services/USA_Structures/FeatureServer/0/query?where=1%3D1&outFields=*&geometry=-122.5,37.7,-122.4,37.8&geometryType=esriGeometryEnvelope&inSR=4326&spatialRel=esriSpatialRelIntersects&resultRecordCount=5&f=json"
```

**Parameters:**
- `geometry=-122.5,37.7,-122.4,37.8` - Bounding box (San Francisco area)
- `geometryType=esriGeometryEnvelope` - Rectangle query
- `resultRecordCount=5` - Limit to 5 results for testing
- `f=json` - Return JSON format

**Expected Output:** JSON with building footprint polygons and attributes

**Alternative:** If API is rate-limited, download state GDB from: https://gis-fema.hub.arcgis.com/pages/usa-structures

---

## Test 2: Prithvi Flood Segmentation (HuggingFace)
**Question:** Can we call Prithvi-EO-2.0 via HuggingFace Spaces API?

**HuggingFace Space:** https://huggingface.co/spaces/ibm-nasa-geospatial/Prithvi-EO-2.0-Sen1Floods11-demo

**Test Script (Python):**
```python
from gradio_client import Client

# Connect to the HuggingFace Space
client = Client("ibm-nasa-geospatial/Prithvi-EO-2.0-Sen1Floods11-demo")

# Test with a sample Sentinel-2 image
# Need: Sentinel-2 L1C GeoTIFF with bands (Blue, Green, Red, Narrow NIR, SWIR, SWIR2)
result = client.predict(
    "path/to/sentinel2_image.tif",  # Input image
    api_name="/predict"
)
print(result)  # Should return flood segmentation mask
```

**Requirements:**
- `pip install gradio_client`
- Sample Sentinel-2 image (can download from Sentinel Hub or use demo images)

**Sample Images:** Check HuggingFace Space for example images at bottom of demo page

**Input Format Required:**
- Sentinel-2 L1C image
- Either all 13 bands OR the 6 Prithvi bands (Blue, Green, Red, Narrow NIR, SWIR, SWIR 2)
- Recommended size: 500-1000 pixels
- Images > 256x256 use sliding window (may have patch artifacts)

---

## Test 3: Sentinel Hub API (Sentinel-2 Imagery)
**Question:** Can we fetch Sentinel-2 imagery with specific bands for Prithvi?

**Prerequisites:**
1. Create free account at https://www.sentinel-hub.com/
2. Get OAuth credentials (Client ID + Secret)

**Test Script (Python):**
```python
import requests

# OAuth2 token
auth_url = "https://services.sentinel-hub.com/oauth/token"
auth_response = requests.post(auth_url, data={
    "grant_type": "client_credentials",
    "client_id": "YOUR_CLIENT_ID",
    "client_secret": "YOUR_CLIENT_SECRET"
})
token = auth_response.json()["access_token"]

# Process API request
process_url = "https://services.sentinel-hub.com/api/v1/process"
headers = {"Authorization": f"Bearer {token}"}

# Evalscript to get Prithvi bands
evalscript = """
//VERSION=3
function setup() {
  return {
    input: ["B02", "B03", "B04", "B8A", "B11", "B12"],
    output: { bands: 6, sampleType: "FLOAT32" }
  };
}
function evaluatePixel(sample) {
  return [sample.B02, sample.B03, sample.B04, sample.B8A, sample.B11, sample.B12];
}
"""

payload = {
    "input": {
        "bounds": {
            "bbox": [-122.5, 37.7, -122.4, 37.8],  # San Francisco
            "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}
        },
        "data": [{
            "type": "sentinel-2-l1c",
            "dataFilter": {"timeRange": {"from": "2024-01-01", "to": "2024-01-31"}}
        }]
    },
    "output": {
        "width": 512,
        "height": 512,
        "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}]
    },
    "evalscript": evalscript
}

response = requests.post(process_url, headers=headers, json=payload)
with open("sentinel2_output.tif", "wb") as f:
    f.write(response.content)
print("Saved sentinel2_output.tif")
```

**Alternative (No API Key):** Use Copernicus Browser to manually download sample imagery:
https://browser.dataspace.copernicus.eu/

---

## Test 4: Leaflet Map Overlay
**Question:** Can we display flood mask + buildings on a map?

**Test HTML (static/test_map.html):**
```html
<!DOCTYPE html>
<html>
<head>
  <title>Flood Map Test</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <style>
    #map { height: 100vh; width: 100%; }
    .flood-area { fill: rgba(0, 100, 255, 0.4); stroke: blue; }
    .building { fill: rgba(255, 0, 0, 0.6); stroke: red; }
  </style>
</head>
<body>
  <div id="map"></div>
  <script>
    // Initialize map
    var map = L.map('map').setView([37.75, -122.45], 12);

    // GIBS satellite base layer
    var gibs = L.tileLayer(
      'https://gibs-a.earthdata.nasa.gov/wmts/epsg3857/best/MODIS_Terra_CorrectedReflectance_TrueColor/default/2024-01-15/GoogleMapsCompatible_Level9/{z}/{y}/{x}.jpg',
      { maxZoom: 9, attribution: 'NASA GIBS' }
    ).addTo(map);

    // Test flood polygon (mock data)
    var floodArea = L.polygon([
      [37.76, -122.47],
      [37.76, -122.43],
      [37.74, -122.43],
      [37.74, -122.47]
    ], {color: 'blue', fillOpacity: 0.4}).addTo(map);
    floodArea.bindPopup('Flood Zone - 2.5 sq km');

    // Test building markers (mock data)
    var buildings = [
      {lat: 37.755, lon: -122.45, name: "Building A", sqft: 5000},
      {lat: 37.752, lon: -122.44, name: "Building B", sqft: 3200}
    ];
    buildings.forEach(function(b) {
      L.circleMarker([b.lat, b.lon], {radius: 8, color: 'red'})
        .bindPopup(b.name + '<br>' + b.sqft + ' sq ft')
        .addTo(map);
    });
  </script>
</body>
</html>
```

---

## Validation Checklist

| Test | Status | Notes |
|------|--------|-------|
| Test 1: USA Structures API | ⬜ Pending | Try curl command |
| Test 2: Prithvi HuggingFace | ⬜ Pending | Need sample image |
| Test 3: Sentinel Hub API | ⬜ Pending | Need API key |
| Test 4: Leaflet overlay | ⬜ Pending | Static HTML test |

---

## Order of Testing

1. **Test 1 (USA Structures)** - No API key needed, quick curl test
2. **Test 4 (Leaflet)** - No backend needed, just HTML
3. **Test 2 (Prithvi)** - Need sample image, may have rate limits
4. **Test 3 (Sentinel Hub)** - Need to create account and get API key

## If Tests Fail

| Test | Fallback |
|------|----------|
| USA Structures API blocked | Download state GDB files |
| Prithvi HuggingFace rate limited | Self-host on Cloud Run |
| Sentinel Hub unavailable | Use Copernicus Open Access Hub |
| GIBS tiles fail | Use OpenStreetMap base layer |
