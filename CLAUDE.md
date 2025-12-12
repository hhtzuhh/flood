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
- [ ] Sentinel Hub imagery fetcher
- [ ] Prithvi flood segmentation
- [ ] Main pipeline orchestration
