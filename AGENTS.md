# AGENTS.md — fetch_dem

Small utility to download and reproject a user-specified region of the
global DEMs hosted by OpenTopography. The thing a newcomer gets wrong: the
vertical datum and the frame. Each `demtype` has a declared horizontal frame
and vertical reference in the `PRODUCTS` table of
`fetch_dem/opentopo_utils.py`, and every output is written with that CRS.
That table is load-bearing.

## Environment

No environment file ships with the repo. Needs python 3.8+, GDAL 3+ with
python bindings (`osgeo`), pyproj, geopandas, rasterio, and requests.
`setup.py` declares all but GDAL, which pip cannot install portably: install
GDAL with its bindings first (conda-forge), then `pip install .`.

## Commands

    python download_global_DEM.py -h        # CLI entry point (repo root)
    python -m pytest tests/                 # offline: CRS logic and hygiene screens

The tests make no network requests. A real run reads the OpenTopography
public bucket (no key) or the API (`-apikey`, or the `OT_API_KEY`
environment variable).

## Layout

- `download_global_DEM.py`: the CLI, at the repo root. It is not installed
  as a console script.
- `fetch_dem/opentopo_utils.py`: `PRODUCTS` and `LOCAL_ELLIPSOIDAL` tables,
  `get_target_crs()` (source and output CRS), `fetch_bucket()` and
  `fetch_api()` (a window on the product's grid, or a mosaic VRT of native
  Copernicus tiles), and `get_dem()` (one `gdal.Warp` call, then CRS
  storage).

## Conventions and pitfalls

- Copernicus products (`COP30`, `COP30_E`, `COP90`) are declared on ITRF2014
  (EPSG:9000 horizontal, EPSG:7912 for ellipsoidal heights), not the WGS84
  ensemble the files are labeled with. A requested WGS84 UTM zone is rebuilt
  on ITRF2014. The other products keep EPSG:4326 / EPSG:4979. Changing a
  frame or vertical entry in `PRODUCTS` changes the CRS of every output of
  that type: check the provider metadata first.
- `COP30_E`, `SRTMGL1_E` and `AW3D30_E` are served by OpenTopography and
  fetched directly. The types in `LOCAL_ELLIPSOIDAL` are fetched as the
  geoid-referenced product and shifted in the warp; PROJ needs the geoid
  grid (installed, or `PROJ_NETWORK=ON`). Without the grid PROJ returns the
  geoid heights unchanged and reports no error, so
  `check_vertical_transform()` and the `ONLY_BEST=YES` warp option must stay.
- When heights stay on the geoid, the warp gets the 2D CRSs only and the
  compound CRS is written afterward. A compound-to-compound warp across a
  horizontal datum change (ITRF2014 to NAD83(2011)) runs the height through
  the 3D datum shift: 1.10 m in Michigan.
- Every warp passes `errorThreshold=0`. The GDAL default (0.125 pixel)
  misplaced 1 arc-second pixels by about 1.2 m in a UTM output.
- Output is Float32. An integer product (NASADEM, SRTM) would otherwise round
  the geoid offset to whole meters.
- A projected CRS with ellipsoidal heights cannot be stored in GeoTIFF keys.
  `get_dem()` stores the 2D CRS in the file and the 3D CRS in the `.aux.xml`
  sidecar. Do not set the 3D CRS on the file in update mode: GDAL then writes
  an unusable engineering CRS into the GeoTIFF.
- Poleward of 50 degrees the Copernicus tiles keep the native ESA longitude
  spacing. The global VRT and the API duplicate columns to fill a uniform
  grid. `fetch_bucket()` mosaics the native tiles instead and the warp
  resamples them. Passing tiles to the warp one by one cuts the kernel off at
  tile edges (errors of several meters in the edge columns); keep the mosaic
  and its padding. The mosaic sits on the grid of the finest band among the
  tiles whose 1 degree cell intersects the unpadded bounds, so that band is
  not resampled twice. A finer tile that is only in the padding must not set
  the grid. Tiles reach half a pixel past their cell and share edge rows:
  test the cell, not the tile extent, and list the chosen-grid tiles last in
  the VRT so their edge pixels are read unchanged.
- The bucket window (`get_window()`) is built to match the API window pixel
  for pixel. Keep that property when changing it.
- The API key goes in the request parameters. Never print the request URL or
  an unredacted error body; `requests` exceptions carry the URL too.
- The API allows 50 calls per 24 hours per key. Test with `-source bucket`.
- A source nodata value of 0 (SRTMGL3) is ignored: it masks sea-level land.
- The `EU_DTM` vertical entry (EGM2008) and the `GEDI_L3` passthrough were
  carried over, not verified against provider metadata.
- The `output_res` argument of `get_dem()` is unused (GDAL picks the output
  resolution).

## Workspace

- Experimental work goes in `sandbox/` (gitignored except
  `sandbox/README.md`), one dated dir per experiment:
  `sandbox/YYYYMMDD_slug/`, self-contained (scripts, figures, notes).
  Nothing in `sandbox/` is importable from package code.
- Downloaded DEMs and other run outputs do not belong in the repo tree; pass
  `-out_fn` with a path outside it.
