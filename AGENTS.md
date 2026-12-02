# AGENTS.md — fetch_dem

Small utility to request, download, and reproject a user-specified region of
the global DEMs served by the OpenTopography API. The thing a newcomer gets
wrong: the vertical datum. Each `demtype` has a fixed source vertical
reference (EGM96 or EGM2008 geoid, or WGS84 ellipsoid), and most `_E`
(ellipsoidal) variants are not served by OpenTopography; they are computed
locally with `gdalwarp` after download. The two CRS lookup tables at the
bottom of `fetch_dem/opentopo_utils.py` are load-bearing.

## Environment

No environment file ships with the repo. Needs python 3.8+, GDAL 3+ with its
command-line tools (`gdalwarp`, `gdal_edit.py`) on PATH, geopandas, shapely,
rasterio, and requests. `setup.py` declares only `requests`, so a plain
`pip install .` does not give a working environment by itself.

## Commands

    python download_global_DEM.py -h        # CLI entry point (repo root)
    python -m pytest tests/                 # hygiene screens only, no network

There are no functional tests. Any real run needs network access and an
OpenTopography API key (`-apikey`, or the `OT_API_KEY` environment variable).

## Layout

- `download_global_DEM.py`: the CLI, at the repo root. It is not installed
  as a console script.
- `fetch_dem/opentopo_utils.py`: `get_dem()` (download, optional warp, CRS
  tagging) and the `horizontal_crs_dict` / `vertical_geoid_proj_dict` tables.

## Conventions and pitfalls

- `get_dem()` prints the full request URL, which contains the API key. Do
  not paste run output into issues, PRs, or logs that get shared without
  removing it.
- `_E` handling: `SRTMGL1_E` and `AW3D30_E` are requested from OpenTopography
  directly. `SRTMGL3_E`, `SRTM15Plus_E`, `NASADEM_E`, `COP30_E`, `COP90_E`
  (and `EU_DTM_E`, which `get_dem()` accepts but the CLI does not offer) are
  fetched as the geoid-referenced base product and converted with a compound
  source and target CRS in `gdalwarp`. That conversion depends on PROJ having
  the geoid grid available; the code does not check that the shift was
  applied.
- The CLI passes `proj=None` when `-out_proj` is not given; calling
  `get_dem()` from Python without `proj` uses its default `'EPSG:4326'` and
  always goes through `gdalwarp` with cubic resampling.
- Shell commands run through `run_bash_command()`, which prints the return
  code and continues. A failed `gdalwarp` or `gdal_edit.py` does not stop the
  run, and a failed API request exits with status 0. Check that the output
  exists and has the expected CRS.
- An existing file at `out_fn` is deleted before the request is made. An
  existing `<out_fn stem>_temp.tif` is reused instead of downloaded again.
- `distutils` is imported in `setup.py` and `opentopo_utils.py`. It left the
  standard library in python 3.12 and only resolves where setuptools
  provides it.
- The `output_res` argument of `get_dem()` is unused (GDAL picks the output
  resolution).
- The README usage notes still mention `-bound_shp`; the current flags are
  `-vector_fn` and `-raster_fn`.

## Workspace

- Experimental work goes in `sandbox/` (gitignored except
  `sandbox/README.md`), one dated dir per experiment:
  `sandbox/YYYYMMDD_slug/`, self-contained (scripts, figures, notes).
  Nothing in `sandbox/` is importable from package code.
- Downloaded DEMs and other run outputs do not belong in the repo tree; pass
  `-out_fn` with a path outside it.
