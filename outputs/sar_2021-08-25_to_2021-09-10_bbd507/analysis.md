# SAR Flood Detection Analysis

**Sensor:** Sentinel-1 SAR (Cloud-Penetrating Radar)
**Run ID:** `bbd507`
**Date Range:** 2021-08-25 to 2021-09-10
**Bounding Box:** [-91.5, 30.0, -91.0, 30.5]
**Images Processed:** 3
**Generated:** 2025-12-12T19:03:03.615538

## SAR Advantages
- Sees through clouds and rain
- Works day and night
- Water appears dark (low radar backscatter)

---

## Timeline

### T+0h - 2021-08-29

| Type | File |
|------|------|
| SAR Raw | `2021-08-29_t0_sar.tif` |
| **Water Mask** | `2021-08-29_t0_sar_water_mask.png` |

![Water Mask](2021-08-29_t0_sar_water_mask.png)

---

### T+1h - 2021-09-03

| Type | File |
|------|------|
| SAR Raw | `2021-09-03_t1_sar.tif` |
| **Water Mask** | `2021-09-03_t1_sar_water_mask.png` |

![Water Mask](2021-09-03_t1_sar_water_mask.png)

---

### T+2h - 2021-09-10

| Type | File |
|------|------|
| SAR Raw | `2021-09-10_t2_sar.tif` |
| **Water Mask** | `2021-09-10_t2_sar_water_mask.png` |

![Water Mask](2021-09-10_t2_sar_water_mask.png)

---

## Change Detection

**Legend:**
- 🔴 RED = New water (flooding)
- 🔵 BLUE = Receded water
- ⚪ WHITE = Permanent water
- ⚫ BLACK = Dry land

### 2021-08-29 → 2021-09-03

- **New Flooding:** 1.68%
- **Receded Water:** 47.84%

![Change Map](change_2021-08-29_to_2021-09-03.png)

---

### 2021-09-03 → 2021-09-10

- **New Flooding:** 48.22%
- **Receded Water:** 0.58%

![Change Map](change_2021-09-03_to_2021-09-10.png)

---
