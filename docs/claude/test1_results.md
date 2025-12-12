# Test 1 Results: USA Structures API

## Status: ✅ PASSED

## Working Endpoint
```
https://services2.arcgis.com/FiaPA4ga0iQKduv3/arcgis/rest/services/USA_Structures_View/FeatureServer/0
```

## Available Fields
- `BUILD_ID` - Unique building identifier
- `PROP_ADDR` - Street address
- `PROP_CITY` - City name
- `PROP_ST` - State name
- `PROP_ZIP` - ZIP code
- `SQFEET` - Building area in square feet
- `SQMETERS` - Building area in square meters
- `LATITUDE`, `LONGITUDE` - Coordinates
- `HEIGHT` - Building height
- `OCC_CLS` - Occupancy class
- `FIPS` - County FIPS code
- Plus many more (see full list in validation_plan.md)

## Working Query Examples

### Example 1: Get 2 buildings (no geometry)
```bash
curl "https://services2.arcgis.com/FiaPA4ga0iQKduv3/arcgis/rest/services/USA_Structures_View/FeatureServer/0/query?where=1%3D1&outFields=BUILD_ID,PROP_ADDR,PROP_CITY,PROP_ST,SQFEET&returnGeometry=false&resultRecordCount=2&f=json"
```

### Example 2: Get buildings with geometry as GeoJSON
```bash
curl "https://services2.arcgis.com/FiaPA4ga0iQKduv3/arcgis/rest/services/USA_Structures_View/FeatureServer/0/query?where=OBJECTID<100&outFields=BUILD_ID,PROP_CITY,PROP_ST,SQFEET,LATITUDE,LONGITUDE&returnGeometry=true&outSR=4326&resultRecordCount=5&f=geojson"
```

### Example 3: Python code
```python
import requests

url = "https://services2.arcgis.com/FiaPA4ga0iQKduv3/arcgis/rest/services/USA_Structures_View/FeatureServer/0/query"

params = {
    "where": "OBJECTID < 100",  # Simple filter
    "outFields": "BUILD_ID,PROP_CITY,PROP_ST,SQFEET,LATITUDE,LONGITUDE",
    "returnGeometry": "true",
    "outSR": "4326",  # WGS84 coordinate system
    "resultRecordCount": "10",
    "f": "geojson"
}

response = requests.get(url, params=params)
geojson_data = response.json()

# Loop through buildings
for feature in geojson_data["features"]:
    props = feature["properties"]
    coords = feature["geometry"]["coordinates"]
    print(f"Building {props['BUILD_ID']}: {props['SQFEET']} sqft in {props['PROP_ST']}")
```

## Sample Response (GeoJSON)
```json
{
  "type": "FeatureCollection",
  "features": [
    {
      "type": "Feature",
      "geometry": {
        "type": "Polygon",
        "coordinates": [
          [
            [-114.023783804147, 36.5373770598258],
            [-114.023861212874, 36.5374693688677],
            [-114.023792578891, 36.5375068487915],
            [-114.023715169266, 36.5374145390726],
            [-114.023783804147, 36.5373770598258]
          ]
        ]
      },
      "properties": {
        "BUILD_ID": 6087046,
        "PROP_CITY": null,
        "PROP_ST": "Arizona",
        "SQFEET": 924.3223,
        "LATITUDE": 36.53744195413039,
        "LONGITUDE": -114.0237881914697
      }
    }
  ]
}
```

## Key Findings

### ✅ What Works
- Querying via HTTP/curl - **NO AUTH REQUIRED**
- Getting GeoJSON format with building footprints (polygons)
- Filtering by OBJECTID, state, etc.
- Supports up to 2000 records per request (`maxRecordCount: 2000`)

### ⚠️ Limitations
- Spatial queries (bounding box with lat/lon) are tricky - need proper format
- Some buildings have null addresses/cities
- Need to paginate for large areas (2000 record limit)
- `exceededTransferLimit: true` means more data is available

### 💡 Recommended Approach for Our Project
**For flood zone queries:**
1. Get flood polygon coordinates (from Prithvi)
2. Query buildings using a simple lat/lon range filter:
   ```
   where=LATITUDE>37.7 AND LATITUDE<37.8 AND LONGITUDE>-122.5 AND LONGITUDE<-122.4
   ```
3. Or use geometry parameter with proper encoding
4. Return as GeoJSON for direct use in Leaflet

**Alternative:** For better spatial queries, use the ArcGIS Python API:
```bash
pip install arcgis
```

## Next Steps
- ✅ Test 1 complete - We can get building data via API
- ⬜ Test 2 - Try Prithvi flood segmentation
- ⬜ Test 3 - Get Sentinel-2 imagery
- ⬜ Test 4 - Display on Leaflet map
