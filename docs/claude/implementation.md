# Flood Detection & Damage Estimation System - Implementation Plan

## Overview
Build an MVP/Demo for real-time flood detection using satellite imagery, AI segmentation, and building damage estimation.

## Architecture
```
┌──────────────┐    ┌─────────────┐    ┌──────────────┐    ┌─────────────┐
│ Sentinel Hub │───▶│  FastAPI    │───▶│ Prithvi-EO   │───▶│   Gemini    │
│ (Sentinel-2) │    │  Backend    │    │ (HuggingFace)│    │  (Analysis) │
└──────────────┘    └─────────────┘    └──────────────┘    └─────────────┘
       │                   │                   │                   │
       │                   ▼                   ▼                   ▼
       │           ┌─────────────┐    ┌──────────────┐    ┌─────────────┐
       │           │USA Structures│   │ Flood Mask   │    │   Report    │
       │           │ (ArcGIS API)│    │  (GeoJSON)   │    │ Generation  │
       │           └─────────────┘    └──────────────┘    └─────────────┘
       │                   │                   │                   │
       │                   └───────────────────┴───────────────────┘
       │                                       │
       ▼                                       ▼
┌─────────────┐                     ┌─────────────────┐
│  GIBS API   │────────────────────▶│  Leaflet Map    │
│ (Viz Layer) │                     │  (Frontend UI)  │
└─────────────┘                     └─────────────────┘
```

**Data Flow:**
1. User selects region + date on Leaflet map (with GIBS background)
2. Backend fetches Sentinel-2 imagery from Sentinel Hub API
3. Imagery sent to Prithvi-EO-2.0 for flood segmentation
4. Flood mask converted to GeoJSON polygon
5. Query USA Structures for buildings in flood zone
6. Gemini analyzes data and generates report
7. Results displayed on map with building overlays

## Tech Stack
- **Backend**: Python + FastAPI
- **Frontend**: HTML/JS + Leaflet
- **AI Models**:
  - Prithvi-EO-2.0 via HuggingFace Spaces API (fallback: Cloud Run)
  - Gemini API for analysis and recommendations (API key ready ✓)
- **Data Sources**:
  - Sentinel Hub API for Sentinel-2 imagery (Prithvi model input)
  - GIBS WMTS API for map visualization layer
  - ArcGIS REST API for USA Structures

## API Keys Required
- [x] Gemini API key (ready)
- [ ] Sentinel Hub API key (free tier available at https://www.sentinel-hub.com/)

---

## Implementation Steps

### Phase 1: Project Setup
1. Create project structure:
   ```
   /app
     /api          # FastAPI routes
     /services     # Business logic (GIBS, Prithvi, Gemini, ArcGIS)
     /static       # Frontend HTML/JS/CSS
     /models       # Pydantic models
   /tests
   requirements.txt
   main.py
   ```
2. Install dependencies: fastapi, uvicorn, httpx, google-generativeai, rasterio, geojson, shapely

### Phase 2: Sentinel Hub Imagery Service
1. Create `services/sentinel_service.py`:
   - Authenticate with Sentinel Hub API (OAuth2)
   - Fetch Sentinel-2 L1C imagery for given bounding box and date
   - Request specific bands required by Prithvi: Blue (B02), Green (B03), Red (B04), Narrow NIR (B8A), SWIR (B11), SWIR2 (B12)
   - Return as GeoTIFF with proper georeferencing
2. API endpoints to use:
   - Process API: `https://services.sentinel-hub.com/api/v1/process`
   - Catalog API: `https://services.sentinel-hub.com/api/v1/catalog/search`
3. Example evalscript for band extraction:
   ```javascript
   //VERSION=3
   function setup() {
     return { input: ["B02","B03","B04","B8A","B11","B12"], output: { bands: 6, sampleType: "FLOAT32" }};
   }
   function evaluatePixel(sample) {
     return [sample.B02, sample.B03, sample.B04, sample.B8A, sample.B11, sample.B12];
   }
   ```

### Phase 2b: GIBS Visualization Layer
1. Create `services/gibs_service.py`:
   - Provide WMTS tile URLs for Leaflet base layer
   - Support recent imagery for context visualization
2. URL pattern (from gibs-web-examples):
   ```
   https://gibs-{a-c}.earthdata.nasa.gov/wmts/epsg4326/best/{layer}/default/{YYYY-MM-DD}/{tileMatrixSet}/{z}/{y}/{x}.jpg
   ```

### Phase 3: Prithvi Flood Segmentation
1. Create `services/prithvi_service.py`:
   - Option A: Call HuggingFace Spaces API (gradio_client)
   - Option B: Self-host model on Cloud Run (fallback)
2. Input: GeoTIFF from GIBS
3. Output: Flood segmentation mask (binary or multi-class)
4. Convert mask to GeoJSON polygons for map overlay

### Phase 4: USA Structures Integration
1. Create `services/arcgis_service.py`:
   - Query FEMA USA Structures via ArcGIS REST API
   - Endpoint: `https://services.arcgis.com/P3ePLMYs2RVChkJx/arcgis/rest/services/USA_Structures/FeatureServer/0/query`
   - Filter by bounding box (flood region)
2. Return building footprints as GeoJSON
3. Calculate intersection with flood mask to identify affected buildings

### Phase 5: Gemini AI Agent
1. Create `services/gemini_service.py`:
   - Initialize Gemini API client
   - Build prompts with context:
     - Flood area (sq km)
     - Number of affected buildings
     - Building types and estimated values
2. Agent capabilities:
   - Cost estimation for flood damage
   - Evacuation route suggestions
   - Mitigation recommendations
   - Real-time Q&A about the flood situation

### Phase 6: FastAPI Backend
1. Create API endpoints in `api/routes.py`:
   - `POST /api/analyze` - Main analysis endpoint
     - Input: { lat, lon, radius_km, date }
     - Output: { flood_mask_geojson, affected_buildings, analysis }
   - `GET /api/imagery` - Fetch GIBS imagery preview
   - `POST /api/chat` - Gemini chat for follow-up questions
2. CORS middleware for frontend

### Phase 7: Leaflet Frontend
1. Create `static/index.html`:
   - Leaflet map with GIBS base layer
   - Drawing tools to select region of interest
   - Date picker for temporal analysis
2. Create `static/app.js`:
   - GIBS tile layer integration (from gibs-web-examples patterns)
   - Overlay flood mask GeoJSON
   - Overlay affected buildings with popups
   - Sidebar for Gemini chat interface
3. Create `static/styles.css`:
   - Map styling, sidebar layout

---

## Key Files to Create
1. `main.py` - FastAPI app entry point
2. `app/api/routes.py` - API endpoints
3. `app/services/sentinel_service.py` - Sentinel Hub imagery fetching (for Prithvi)
4. `app/services/gibs_service.py` - GIBS tile URLs (for map visualization)
5. `app/services/prithvi_service.py` - Flood segmentation
6. `app/services/arcgis_service.py` - USA Structures query
7. `app/services/gemini_service.py` - AI analysis agent
8. `app/static/index.html` - Frontend UI
9. `app/static/app.js` - Frontend logic
10. `requirements.txt` - Dependencies
11. `.env.example` - Environment variables template

## Reference Files (from gibs-web-examples)
- `/gibs-web-examples/examples/leaflet/geographic-epsg4326.js` - GIBS + Leaflet pattern
- `/gibs-web-examples/examples/leaflet/time.js` - Date/time handling
- `/gibs-web-examples/examples/leaflet/webmercator-epsg3857.js` - Web Mercator setup

## Open Questions / Risks
1. **HuggingFace Spaces API limits** - May need to self-host on Cloud Run if rate limited
2. ~~**Prithvi input format**~~ - RESOLVED: Using Sentinel Hub API for Sentinel-2 imagery
3. **USA Structures API rate limits** - May need to cache or download subset for demo regions
4. **Sentinel-2 revisit time** - 5-day revisit, may not have recent imagery for all locations
5. **Sentinel Hub free tier limits** - 30,000 requests/month should be sufficient for MVP

## Environment Variables Needed
```
GEMINI_API_KEY=your_gemini_key
SENTINEL_HUB_CLIENT_ID=your_client_id
SENTINEL_HUB_CLIENT_SECRET=your_client_secret
```
