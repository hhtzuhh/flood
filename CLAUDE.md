# Flood Detection MVP - Project Context

## Project Overview
Real-time flood detection system using satellite imagery and AI segmentation.

## Current Feature: NYC Flood Detection MVP
**Branch**: `feature/nyc-flood-detection-mvp`

**Goal**: Single Python script that:
1. Fetches NYC Sentinel-2 imagery from Sentinel Hub
2. Runs flood segmentation via Prithvi-EO-2.0 on HuggingFace
3. Saves results to output folder

## Architecture
```
Sentinel Hub API → run_flood_detection.py → Prithvi HuggingFace → outputs/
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
```
SENTINEL_HUB_CLIENT_ID=xxx
SENTINEL_HUB_CLIENT_SECRET=xxx
```

## APIs Used
- **Sentinel Hub**: OAuth2 auth, Process API for imagery
- **HuggingFace Spaces**: Prithvi-EO-2.0-Sen1Floods11-demo

## Progress
- [x] Feature branch created
- [x] CLAUDE.md context file created
- [x] Sentinel Hub imagery fetcher (run_flood_detection.py)
- [x] Prithvi flood segmentation (run_prithvi())
- [x] Main pipeline orchestration (main())
- [x] End-to-end testing - SUCCESS!

## Test Results
**Pipeline tested successfully!** Outputs:
- `outputs/nyc_sentinel.tif` - 2.1 MB (Sentinel-2 6-band)
- `outputs/nyc_original.webp` - 33 KB
- `outputs/nyc_flood_mask.webp` - 23 KB
- `outputs/nyc_overlay.webp` - 40 KB

## Running the Script
```bash
# For corporate networks with Zscaler:
export SSL_CERT_FILE="$(pwd)/combined_certs.pem"
export REQUESTS_CA_BUNDLE="$(pwd)/combined_certs.pem"

# Run the script
source .venv/bin/activate
python run_flood_detection.py
```

## Recent Commits
- `c4b68c4` feat: initialize feature branch and context
- `0eff94f` feat: add Sentinel Hub NYC imagery fetcher
- `a294341` feat: add Prithvi flood segmentation
- `f333c04` feat: complete NYC flood detection MVP pipeline
- `f85c472` fix: add SSL cert support for corporate networks
