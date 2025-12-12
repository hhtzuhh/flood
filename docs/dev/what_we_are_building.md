ok, I want to get image data from GIBS(https://www.earthdata.nasa.gov/engage/open-data-services-software/earthdata-developer-portal/gibs-api)
and then feed into Prithvi to get a flood segmentation.

and then I would try to map USA_structures, that contains building.
and we are building an AI agent use Gemini
to help real time(near real time) to find out flood region
and then could potential estimate cose, mitigate, or plan evaculation plan.

and present on map, maybe google map or other map lib, like for visualization

I think USA_strucures provide building info

====
https://huggingface.co/spaces/ibm-nasa-geospatial/Prithvi-EO-2.0-Sen1Floods11-demo
Prithvi-EO-2.0 Sen1Floods11 Demo
Prithvi-EO-2.0 is the second generation EO foundation model developed by the IBM and NASA team. This demo showcases the fine-tuned Prithvi-EO-2.0-300M-TL model to detect water using Sentinel 2 imagery from on the sen1floods11 dataset. More details can be found here.

The user needs to provide a Sentinel-2 L1C image with either all the 13 bands or the six Prithvi bands (Blue, Green, Red, Narrow NIR, SWIR, SWIR 2). The demo code selects the required bands. We recommend submitting images of 500 to ~1000 pixels for faster processing time. Images bigger than 256x256 are processed using a sliding window approach which can lead to artefacts between patches.

Optionally, the location information is extracted from the tif files while the temporal information can be provided in the filename in the format <date>T<time> or <year><julian day>T<time> (HLS format). Some example images are provided at the end of this page.