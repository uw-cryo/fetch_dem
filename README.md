# fetch_dem
Utility to download and process a user-specified region of the global DEMs hosted by OpenTopography. In the future, we plan to add support to fetch DEMs from other resources. Currently the tools have been tested to run on *nix systems (e.g., Linux, Mac OS X) only.

## Background
OpenTopography hosts several Global DEM datasets in cloud-optimized formats (https://portal.opentopography.org/apidocs/#/Public/getGlobalDem). This python script provides a high-level interface to fetch a user-specified region of interest. The script writes a GeoTIFF with an explicit horizontal and vertical coordinate reference system (CRS). This can be run interactively, or called by other scripts.

## Usage
```console
> python download_global_DEM.py -h
usage: download_global_DEM.py [-h]
                              [-demtype {AW3D30,AW3D30_E,COP30,COP30_E,COP90,COP90_E,EU_DTM,GEDI_L3,NASADEM,NASADEM_E,SRTM15Plus,SRTM15Plus_E,SRTMGL1,SRTMGL1_E,SRTMGL3,SRTMGL3_E}]
                              (-extent EXTENT | -vector_fn VECTOR_FN | -raster_fn RASTER_FN)
                              [-pad PAD] [-apikey APIKEY] [-source {auto,bucket,api}]
                              [-out_fn OUT_FN] [-local_utm] [-out_proj OUT_PROJ]

utility to download global DEMs from opentopo API for a given extent

options:
  -h, --help            show this help message and exit
  -demtype {AW3D30,AW3D30_E,COP30,COP30_E,COP90,COP90_E,EU_DTM,GEDI_L3,NASADEM,NASADEM_E,SRTM15Plus,SRTM15Plus_E,SRTMGL1,SRTMGL1_E,SRTMGL3,SRTMGL3_E}
                        Select the DEM intended to be downloaded, postfix "_E" refers to
                        ellipsoidal heights: ITRF2014 for the Copernicus DEMs, WGS84 for the
                        others (default: COP30)
  -extent EXTENT        Bounding box extent in single quotes as 'minx miny maxx maxy' in EPSG:4326
                        (latitude and longitude)
  -vector_fn VECTOR_FN  Vector dataset filename specifying desired extent.
  -raster_fn RASTER_FN  Raster dataset filename specifying desired extent.
  -pad PAD              Pad bounds (deg)
  -apikey APIKEY        OpenTopography API key, needed for -source api. Read from the OT_API_KEY
                        environment variable if not provided.
  -source {auto,bucket,api}
                        Data source: OpenTopography public bucket (no API key), OpenTopography
                        API, or auto to try the bucket and then the API (default: auto)
  -out_fn OUT_FN        Desired output filename (default: <demtype>.tif in the current directory)
  -local_utm            Use local UTM projection for the output DEM (default: False)
  -out_proj OUT_PROJ    Output EPSG code for horizontal CRS (e.g., EPSG:4326, EPSG:32610); if non-
                        local UTM CRS is desired. In case "-local_utm" or this option is not
                        selected, will default to the horizontal CRS of the product
```

Example for Copernicus 30 m ellipsoidal heights in the local UTM zone:
```console
> python download_global_DEM.py -demtype COP30_E -extent '-85.44 42.37 -85.32 42.47' -local_utm
```

### Data sources
The `-source` option selects where the data are read from.
- `bucket` reads the OpenTopography public bucket directly. No API key is needed.
- `api` uses the OpenTopography API. An API key is needed.
- `auto` is the default. The script reads the bucket first. If the bucket read fails and an API key is available, the script uses the API.

To use the API, create a free account with OpenTopography to receive an API key. Pass the key to `-apikey` or set the `OT_API_KEY` environment variable. See https://opentopography.org/blog/introducing-api-keys-access-opentopography-global-datasets for details.

For the same bounds, the two sources return the same pixels. The Copernicus DEMs are the exception when the bounds reach 50 degrees latitude or beyond. Poleward of 50 degrees, the native Copernicus grid has a longitude spacing coarser than the nominal spacing. The API fills its uniform grid by repeating native columns. With the `bucket` source, the script resamples the native tiles with cubic interpolation instead.

Bounds that extend beyond the extent of a product are clipped to that extent. The OpenTopography API allows a limited number of calls per day for each key.

### DEM types
- `demtype` can be any of the names listed in the usage above.
- OpenTopography serves ellipsoidal heights for `COP30_E`, `SRTMGL1_E` and `AW3D30_E`. The script fetches these products directly.
- OpenTopography does not serve `COP90_E`, `SRTMGL3_E`, `SRTM15Plus_E` and `NASADEM_E`. For these types, the script fetches the geoid-referenced product and applies the geoid offset locally with PROJ. PROJ needs the geoid grid, either installed or fetched over the network (`PROJ_NETWORK=ON`). The script stops with an error if the grid is not available.

### Output coordinate reference system
| DEM type | Horizontal | Vertical |
| - | - | - |
| `COP30`, `COP90` | ITRF2014 (EPSG:9000) | EGM2008 height (EPSG:3855) |
| `COP30_E`, `COP90_E` | ITRF2014 | ITRF2014 ellipsoidal height (EPSG:7912) |
| `SRTMGL1`, `SRTMGL3`, `SRTM15Plus`, `NASADEM`, `AW3D30` | WGS84 (EPSG:4326) | EGM96 height (EPSG:5773) |
| `SRTMGL1_E`, `SRTMGL3_E`, `SRTM15Plus_E`, `NASADEM_E`, `AW3D30_E` | WGS84 | WGS84 ellipsoidal height (EPSG:4979) |
| `EU_DTM` | ETRS89-extended / LAEA Europe (EPSG:3035) | EGM2008 height (EPSG:3855) |
| `GEDI_L3` | as delivered | not declared |

- The Copernicus files are labeled WGS84 (EPSG:4326) by the provider, which does not name a specific realization. The script declares ITRF2014 for these products. The grid coordinates are not changed.
- With `-local_utm` or `-out_proj`, the DEM is reprojected with cubic resampling when the output CRS differs from the CRS of the product. For the Copernicus DEMs, a requested WGS84 UTM zone is written as the same UTM zone on ITRF2014.
- For an `-out_proj` on another datum (e.g., NAD83(2011)), PROJ applies the horizontal datum transformation with no coordinate epoch. Geoid heights are not changed by that transformation. Ellipsoidal heights are transformed to the ellipsoid of the output datum.
- The output is a Float32 GeoTIFF. The nodata value of the product is kept, and -9999 is used for products without one.
- `-out_proj` accepts a horizontal (2D) CRS only.
- A GeoTIFF cannot store a projected CRS with ellipsoidal heights. For that case, the script stores the horizontal CRS in the GeoTIFF and the full 3D CRS in the `.aux.xml` file next to it. Keep the two files together. The GeoTIFF also carries a `VERTICAL_REFERENCE` metadata item.

### Region of interest
- The region of interest can be a bounding box in longitude and latitude passed to `-extent` ('minx miny maxx maxy').
- The region of interest can also be the extent of a vector file (e.g., shapefile, geojson) passed to `-vector_fn`, or of a raster file passed to `-raster_fn`.
- To interactively define a region of interest, we recommend [geojson.io](https://geojson.io/)
  - Draw a rectangular bounding box
  - Copy/paste the output geojson block and save as a .geojson file
  - Pass this .geojson to `-vector_fn`

## Requirements
- python 3.8+
- GDAL 3+ with python bindings, installed before fetch_dem (for example from conda-forge). `pip install .` installs the other requirements but not GDAL.
- pyproj
- geopandas
- rasterio
- requests

## Authors

[Shashank Bhushan](https://github.com/ShashankBice), [David Shean](https://github.com/dshean), [Scott Henderson](https://github.com/scottyhq)
