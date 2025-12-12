#!/usr/bin/env python3
"""
NYC Flood Detection CLI

Command-line interface for flood detection using Sentinel Hub imagery
and Prithvi AI segmentation.

Usage:
    # Single detection (last 30 days)
    python run_flood_detection.py

    # Time series detection
    python run_flood_detection.py --timeseries --start 2025-11-01 --end 2025-12-01 --num 5

    # Custom bbox
    python run_flood_detection.py --bbox "-74.02,40.70,-73.97,40.75"
"""

import argparse
import sys
from pathlib import Path

# Add server to path for imports
sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv

load_dotenv()


def main():
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        description="NYC Flood Detection using Sentinel Hub and Prithvi AI"
    )
    parser.add_argument(
        "--bbox",
        type=str,
        default="-74.02,40.70,-73.97,40.75",
        help="Bounding box: min_lon,min_lat,max_lon,max_lat (default: NYC)",
    )
    parser.add_argument(
        "--days-back",
        type=int,
        default=30,
        help="Days to search back for imagery (default: 30)",
    )
    parser.add_argument(
        "--timeseries",
        action="store_true",
        help="Run time-series detection instead of single",
    )
    parser.add_argument(
        "--start",
        type=str,
        help="Start date for time-series (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--end",
        type=str,
        help="End date for time-series (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--num",
        type=int,
        default=5,
        help="Number of images for time-series (default: 5)",
    )
    parser.add_argument(
        "--window",
        type=int,
        default=1,
        help="Time window hours between images (default: 1)",
    )
    parser.add_argument(
        "--sar",
        action="store_true",
        help="Use Sentinel-1 SAR (sees through clouds) instead of optical",
    )

    args = parser.parse_args()

    # Parse bbox
    bbox = [float(x) for x in args.bbox.split(",")]
    if len(bbox) != 4:
        print("Error: bbox must have 4 values: min_lon,min_lat,max_lon,max_lat")
        sys.exit(1)

    # Import service (lazy import to allow --help without deps)
    from server.services.flood_detection import FloodDetectionService

    service = FloodDetectionService()

    print("=" * 60)
    print("NYC Flood Detection")
    print("=" * 60)
    print(f"Bbox: {bbox}")

    if args.timeseries:
        # Time-series mode
        if not args.start or not args.end:
            print("Error: --start and --end required for time-series mode")
            sys.exit(1)

        if args.sar:
            # SAR mode (cloud-penetrating)
            print(f"Mode: SAR Time Series (Cloud-Penetrating)")
            print(f"Sensor: Sentinel-1 SAR")
            print(f"Date range: {args.start} to {args.end}")
            print(f"Images: {args.num}")
            print("=" * 60)

            result = service.fetch_sar_time_series(
                bbox=bbox,
                start_date=args.start,
                end_date=args.end,
                num_images=args.num,
                time_window_hours=args.window,
            )

            print("\n" + "=" * 60)
            print(f"SAR Time Series Complete!")
            print(f"Run ID: {result['run_id']}")
            print(f"Directory: {result['detection_dir']}")
            print(f"Images: {len(result['images'])}")
            print("=" * 60)
            for r in result['images']:
                print(f"  {r['label']}: {r['real_date']} -> {r['water_mask_path']}")

            if result.get('change_detection'):
                print("\nChange Detection:")
                for cd in result['change_detection']:
                    print(f"  {cd['before_date']} -> {cd['after_date']}: +{cd['new_flooding_pct']:.1f}% flood, -{cd['receded_water_pct']:.1f}% receded")

        else:
            # Optical mode (Sentinel-2 + Prithvi)
            print(f"Mode: Optical Time Series")
            print(f"Sensor: Sentinel-2 + Prithvi AI")
            print(f"Date range: {args.start} to {args.end}")
            print(f"Images: {args.num}")
            print(f"Time window: {args.window}h")
            print("=" * 60)

            result = service.fetch_time_series(
                bbox=bbox,
                start_date=args.start,
                end_date=args.end,
                num_images=args.num,
                time_window_hours=args.window,
            )

            print("\n" + "=" * 60)
            print(f"Time Series Complete!")
            print(f"Run ID: {result['run_id']}")
            print(f"Directory: {result['detection_dir']}")
            print(f"Images: {len(result['images'])}")
            print("=" * 60)
            for r in result['images']:
                print(f"  {r['label']}: {r['real_date']} -> {r['flood_mask_path']}")

    else:
        # Single detection mode
        print(f"Mode: Single Detection")
        print(f"Days back: {args.days_back}")
        print("=" * 60)

        # Fetch imagery
        print("\nStep 1: Fetching Sentinel-2 imagery...")
        imagery_path = service.fetch_imagery(bbox, args.days_back)

        # Run segmentation
        print("\nStep 2: Running Prithvi flood segmentation...")
        original_path, flood_mask_path, overlay_path = service.run_prithvi(imagery_path)

        print("\n" + "=" * 60)
        print("Flood Detection Complete!")
        print("=" * 60)
        print(f"  Sentinel-2 imagery: {imagery_path}")
        print(f"  Original view:      {original_path}")
        print(f"  Flood mask:         {flood_mask_path}")
        print(f"  Overlay:            {overlay_path}")

    print("=" * 60)


if __name__ == "__main__":
    main()
