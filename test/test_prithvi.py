"""
Test Script for Prithvi-EO-2.0 Flood Segmentation via HuggingFace API

This script tests if we can call the Prithvi flood segmentation model
hosted on HuggingFace Spaces.

Requirements:
    pip install gradio_client

Usage:
    python test_prithvi.py

Model Info:
    - HuggingFace Space: ibm-nasa-geospatial/Prithvi-EO-2.0-Sen1Floods11-demo
    - Input: Sentinel-2 L1C image with 6 bands (Blue, Green, Red, NIR, SWIR, SWIR2)
    - Output: Flood segmentation mask
"""

import os
from gradio_client import Client, handle_file

def test_prithvi_api():
    """Test the Prithvi HuggingFace API with a sample image"""

    print("=" * 60)
    print("Testing Prithvi-EO-2.0 Flood Segmentation API")
    print("=" * 60)

    # Connect to HuggingFace Space
    print("\n1. Connecting to HuggingFace Space...")
    try:
        client = Client("ibm-nasa-geospatial/Prithvi-EO-2.0-Sen1Floods11-demo")
        print("✅ Connected successfully!")
    except Exception as e:
        print(f"❌ Failed to connect: {e}")
        return False

    # Check if we have a sample image
    sample_image_path = "test/sentinel2_output.tif"

    if not os.path.exists(sample_image_path):
        print(f"\n⚠️  No sample image found at {sample_image_path}")
        print("\nTo test with a real image:")
        print("1. Download a Sentinel-2 sample from the HuggingFace demo page")
        print("2. Or download from: https://huggingface.co/spaces/ibm-nasa-geospatial/Prithvi-EO-2.0-Sen1Floods11-demo/tree/main")
        print("3. Save it as test/sample_sentinel2.tif")
        print("\nFor now, let's check the API interface...")

        # View API info
        print("\n2. Checking API interface...")
        try:
            api_info = client.view_api()
            print(f"✅ API is accessible")
            print(f"\nAPI Endpoints: {api_info}")
        except Exception as e:
            print(f"❌ Failed to get API info: {e}")
            return False

        return None  # No image to test with

    # Test with the sample image
    print(f"\n2. Testing with sample image: {sample_image_path}")
    try:
        result = client.predict(
            data_file=handle_file(sample_image_path),
            api_name="/partial"
        )
        print("✅ Prediction successful!")
        print(f"\nResult type: {type(result)}")
        print(f"Number of outputs: {len(result)}")

        # Save the outputs (tuple of 3 images: original, mask, overlay)
        if isinstance(result, tuple) and len(result) == 3:
            import shutil

            output_names = ["original.webp", "flood_mask.webp", "overlay.webp"]
            for i, (temp_path, name) in enumerate(zip(result, output_names)):
                if os.path.exists(temp_path):
                    output_path = f"test/{name}"
                    shutil.copy(temp_path, output_path)
                    print(f"✅ Saved {name} to: {output_path}")

        elif isinstance(result, str) and os.path.exists(result):
            output_path = "test/flood_mask_output.png"
            os.system(f"cp {result} {output_path}")
            print(f"\n✅ Flood mask saved to: {output_path}")

        return True

    except Exception as e:
        print(f"❌ Prediction failed: {e}")
        return False

def main():
    result = test_prithvi_api()

    print("\n" + "=" * 60)
    if result is True:
        print("✅ TEST PASSED: Prithvi API works!")
        print("Next step: Test with real Sentinel-2 imagery from Sentinel Hub")
    elif result is False:
        print("❌ TEST FAILED: Prithvi API not working")
        print("Consider fallback: Self-hosting model on Cloud Run")
    else:
        print("⚠️  TEST INCOMPLETE: Need sample Sentinel-2 image")
        print("But API connection works!")
    print("=" * 60)

if __name__ == "__main__":
    main()
