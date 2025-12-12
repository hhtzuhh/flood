# Flood Detection System - Project Context

## Project Overview
Real-time flood detection and response system using satellite imagery, AI segmentation, and evacuation planning.

## Current Feature: Real-Time Flood Response System
**Branch**: `feature/nyc-flood-detection-mvp`

**Goals**:
1. MVP: Fetch Sentinel-2 imagery → Prithvi flood segmentation → outputs
2. Server: FastAPI + WebSocket real-time updates
3. Database: DuckDB spatial for flood/building data
4. AI: Gemini agents for evacuation planning
5. Frontend: Leaflet web dashboard

## Architecture
```
┌─────────────────┐    ┌──────────────────┐    ┌─────────────────┐
│  Sentinel Hub   │───▶│   FastAPI Server │◀──▶│    DuckDB       │
│  (Imagery)      │    │                  │    │  (Spatial DB)   │
└─────────────────┘    │  ┌────────────┐  │    └─────────────────┘
                       │  │ WebSocket  │  │
┌─────────────────┐    │  │  Manager   │  │    ┌─────────────────┐
│  Prithvi AI     │───▶│  └────────────┘  │◀──▶│   Gemini API    │
│  (HuggingFace)  │    │                  │    │   (AI Agents)   │
└─────────────────┘    │  ┌────────────┐  │    └─────────────────┘
                       │  │ Simulator  │  │
┌─────────────────┐    │  │ (10s delta)│  │    ┌─────────────────┐
│  USA Structures │───▶│  └────────────┘  │───▶│  Web Frontend   │
│  (FEMA API)     │    └──────────────────┘    │  (Leaflet)      │
└─────────────────┘                            └─────────────────┘
```

## Project Structure
```
flood/
├── run_flood_detection.py  # Original MVP script
├── pyproject.toml          # UV package management
├── server/                 # FastAPI server (in progress)
│   ├── __init__.py
│   ├── main.py            # Entry point
│   ├── config.py          # Configuration
│   ├── api/               # REST endpoints
│   ├── websocket/         # Real-time handlers
│   ├── services/          # Business logic
│   └── database/          # DuckDB integration
├── frontend/              # Web dashboard (planned)
├── outputs/               # Detection results
└── data/                  # DuckDB storage
```

## Key Components

### Sentinel-2 Six Bands (Required by Prithvi)
| Band | Name | Purpose |
|------|------|---------|
| B02 | Blue | RGB visualization |
| B03 | Green | RGB visualization |
| B04 | Red | RGB visualization |
| B8A | Narrow NIR | Water/vegetation detection |
| B11 | SWIR 1 | Flood boundary detection |
| B12 | SWIR 2 | Flood boundary detection |

### NYC Test Location
- **Area**: Lower Manhattan / Hudson River
- **Bbox**: [-74.02, 40.70, -73.97, 40.75]

## Files
- `run_flood_detection.py` - Main MVP script (in progress)
- `outputs/` - Results directory
- `.env` - Sentinel Hub credentials

## Environment Variables
```bash
SENTINEL_HUB_CLIENT_ID=xxx      # Sentinel Hub OAuth
SENTINEL_HUB_CLIENT_SECRET=xxx  # Sentinel Hub OAuth
GEMINI_API_KEY=xxx              # Google AI Studio (for agents)
DUCKDB_PATH=./data/flood.duckdb # Database location
```

## APIs Used
- **Sentinel Hub**: OAuth2 auth, Process API for imagery
- **HuggingFace Spaces**: Prithvi-EO-2.0-Sen1Floods11-demo

## Progress

### Phase 0: UV Setup (COMPLETED)
- [x] Create pyproject.toml for UV package management
- [x] Add all dependencies (FastAPI, DuckDB, Gemini, etc.)
- [x] Set up UV virtual environment
- [x] Commit: `68f40e8`

### Phase 1: Server Foundation (COMPLETED)
- [x] Create server directory structure
- [x] Set up FastAPI with health endpoint
- [x] Initialize DuckDB with spatial schema (6 tables + 2 views)
- [x] Wrap flood detection as async service
- [x] Commit: `2f1d798`

### Phase 2: WebSocket Real-Time (COMPLETED)
- [x] Implement connection manager with subscriptions
- [x] Add region/detection filtering
- [x] WebSocket endpoint at /ws
- [x] Commit: `0c07869`

### Phase 3: Data Simulator (COMPLETED)
- [x] 4 scenarios: rising_water, flash_flood, receding, tidal
- [x] Delta GeoJSON generation with coverage tracking
- [x] WebSocket broadcast integration
- [x] Commit: `1f59027`

### Phase 4: Gemini Chat (COMPLETED)
- [x] Simple chat endpoint with flood context
- [x] Chat history persistence
- [x] Flood-aware AI assistant
- [x] Commit: `a5c48bc`

### Phase 4.5: Pipeline Integration (COMPLETED)
- [x] Enable full Sentinel Hub → Prithvi → DuckDB pipeline in API
- [x] Background task for async detection processing
- [x] Status tracking: pending → processing → completed/failed
- [x] ~35 second end-to-end processing time
- [x] Commit: `ae02480`

### Phase 5: Web Frontend (OPTIONAL)
- [ ] Leaflet map with flood overlay
- [ ] WebSocket client for real-time updates

### MVP (COMPLETED)
- [x] Sentinel Hub imagery fetcher
- [x] Prithvi flood segmentation
- [x] Main pipeline orchestration
- [x] End-to-end testing - SUCCESS!

## Test Results
**Pipeline tested successfully!** Outputs:
- `outputs/nyc_sentinel.tif` - 2.1 MB (Sentinel-2 6-band)
- `outputs/nyc_original.webp` - 33 KB
- `outputs/nyc_flood_mask.webp` - 23 KB
- `outputs/nyc_overlay.webp` - 40 KB

## Running

### Setup (UV)
```bash
# Install UV (if not installed)
curl -LsSf https://astral.sh/uv/install.sh | sh
source $HOME/.local/bin/env

# Install dependencies
uv venv .venv
source .venv/bin/activate
uv pip install -e ".[dev]"
```

### Run MVP Script
```bash
# For corporate networks with Zscaler:
export SSL_CERT_FILE="$(pwd)/combined_certs.pem"
export REQUESTS_CA_BUNDLE="$(pwd)/combined_certs.pem"

# Run flood detection
python run_flood_detection.py
```

### Run Server
```bash
# For corporate networks with Zscaler:
export SSL_CERT_FILE="$(pwd)/combined_certs.pem"
export REQUESTS_CA_BUNDLE="$(pwd)/combined_certs.pem"

# Start the server
python -m uvicorn server.main:app --host 127.0.0.1 --port 8765
```

### API Endpoints
- `GET /health` - Server health check
- `POST /api/flood/detect` - Trigger flood detection (Sentinel Hub → Prithvi → DuckDB)
- `GET /api/flood/detections/{id}` - Get detection status and results
- `GET /api/flood/detections/{id}/geojson` - Get flood mask as GeoJSON
- `POST /api/simulation/start` - Start delta simulation
- `POST /api/agents/chat` - Chat with Gemini AI assistant
- `WS /ws` - WebSocket for real-time updates

### Example: Trigger Detection
```bash
curl -X POST http://127.0.0.1:8765/api/flood/detect \
  -H "Content-Type: application/json" \
  -d '{"bbox": [-74.02, 40.7, -73.97, 40.75], "days_back": 30}'
```

## Recent Commits
- `ae02480` feat: enable full Sentinel Hub → Prithvi → DuckDB pipeline
- `a5c48bc` feat: add Gemini AI chat for flood response
- `1f59027` feat: add data feed simulator with 4 scenarios
- `0c07869` feat: add WebSocket real-time updates
- `2f1d798` feat: add FastAPI server foundation with DuckDB
- `68f40e8` chore: migrate to UV package manager
