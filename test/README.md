# Validation Tests

This folder contains test scripts to validate each component of the flood detection system.

## Setup

```bash
# Install dependencies
pip install gradio_client requests
```

## Tests

### Test 1: USA Structures API ✅

**File:** `test_usa_structures.py`

**What it tests:** Can we query building footprints from FEMA's USA Structures dataset?

**Run:**
```bash
python test/test_usa_structures.py
```

**Expected output:**
- ✅ Queries building data successfully
- ✅ Returns GeoJSON with building polygons
- ✅ Creates `test/sample_buildings.geojson`

**Status:** PASSED (no API key needed)

---

### Test 2: Prithvi Flood Segmentation ⬜

**File:** `test_prithvi.py`

**What it tests:** Can we call Prithvi-EO-2.0 model on HuggingFace to get flood masks?

**Run:**
```bash
python test/test_prithvi.py
```

**Requirements:**
- Sample Sentinel-2 image (download from HuggingFace demo page)

**Expected output:**
- ✅ Connects to HuggingFace Spaces API
- ✅ Submits image and gets flood mask
- ✅ Creates `test/flood_mask_output.png`

**Status:** PENDING (need sample image)

---

### Test 3: Sentinel Hub API ⬜

**File:** `test_sentinel_hub.py` (TODO)

**What it tests:** Can we fetch Sentinel-2 imagery with the correct bands?

**Requirements:**
- Sentinel Hub API key (free tier)

**Status:** PENDING (need to create script and get API key)

---

## Test Results

| Test | Status | Notes |
|------|--------|-------|
| USA Structures API | ✅ PASSED | Works via HTTP, no auth needed |
| Prithvi HuggingFace | ⬜ TODO | Need sample image |
| Sentinel Hub API | ⬜ TODO | Need API key |

## Next Steps

1. Get a sample Sentinel-2 image from HuggingFace demo
2. Run `test_prithvi.py` to verify flood segmentation works
3. Sign up for Sentinel Hub free tier
4. Create and run `test_sentinel_hub.py`

## Sample Data

Download sample Sentinel-2 images from:
- HuggingFace demo: https://huggingface.co/spaces/ibm-nasa-geospatial/Prithvi-EO-2.0-Sen1Floods11-demo
- Or use Copernicus Browser: https://browser.dataspace.copernicus.eu/
