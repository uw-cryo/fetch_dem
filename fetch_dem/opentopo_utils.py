#! /usr/bin/env python

import math
import os
import tempfile

API_URL = "https://portal.opentopography.org/API/globaldem"
BUCKET_URL = "https://opentopography.s3.sdsc.edu/raster"

#Horizontal frames
#Copernicus GLO-30/90 grids are labeled EPSG:4326 (WGS84 ensemble). They are declared here as ITRF2014.
#2D codes. The 3D forms with ellipsoidal height are EPSG:7912 (ITRF2014) and EPSG:4979 (WGS84).
ITRF2014 = 'EPSG:9000'
WGS84 = 'EPSG:4326'

#Vertical CRS
EGM96 = 'EPSG:5773'
EGM2008 = 'EPSG:3855'

#Products served by OpenTopography
#frame: horizontal frame declared for the product, None to keep the CRS of the delivered file
#vertical: vertical CRS of the delivered heights, None for ellipsoidal heights (or unknown when frame is None)
#bucket: path of the global VRT on the public bucket
#tiles: (directory, resolution token, suffix) for Copernicus native tiles on the public bucket
PRODUCTS = {
    'COP30': dict(frame=ITRF2014, vertical=EGM2008, bucket='COP30/COP30_hh.vrt',
                  tiles=('COP30/COP30_hh', '10', '_DEM.tif')),
    'COP30_E': dict(frame=ITRF2014, vertical=None, bucket='COP30_E/COP30_E_hh.vrt',
                    tiles=('COP30_E/COP30_E_hh', '10', '_DEM_wgs84.tif')),
    'COP90': dict(frame=ITRF2014, vertical=EGM2008, bucket='COP90/COP90_hh.vrt',
                  tiles=('COP90/COP90_hh', '30', '_DEM.tif')),
    'SRTMGL1': dict(frame=WGS84, vertical=EGM96, bucket='SRTM_GL1/SRTM_GL1_srtm.vrt'),
    'SRTMGL1_E': dict(frame=WGS84, vertical=None, bucket='SRTM_GL1_Ellip/SRTM_GL1_Ellip_srtm.vrt'),
    'SRTMGL3': dict(frame=WGS84, vertical=EGM96, bucket='SRTM_GL3/SRTM_GL3_srtm.vrt'),
    'SRTM15Plus': dict(frame=WGS84, vertical=EGM96, bucket='SRTM15Plus/SRTM15Plus_srtm.vrt'),
    'NASADEM': dict(frame=WGS84, vertical=EGM96, bucket='NASADEM/NASADEM_be.vrt'),
    'AW3D30': dict(frame=WGS84, vertical=EGM96, bucket='AW3D30/AW3D30_global.vrt'),
    'AW3D30_E': dict(frame=WGS84, vertical=None, bucket='AW3D30_E/AW3D30_E_global.vrt'),
    'EU_DTM': dict(frame='EPSG:3035', vertical=EGM2008, bucket='EU_DTM/EU_DTM_be.vrt'),
    #No CRS declared here: output keeps the CRS of the delivered file, with no vertical CRS
    'GEDI_L3': dict(frame=None, vertical=None, bucket='GEDI_L3/GEDI_L3_be.vrt'),
}

#Ellipsoidal versions that OpenTopography does not serve. The base product is fetched and the geoid offset is applied locally.
LOCAL_ELLIPSOIDAL = {
    'COP90_E': 'COP90',
    'SRTMGL3_E': 'SRTMGL3',
    'SRTM15Plus_E': 'SRTM15Plus',
    'NASADEM_E': 'NASADEM',
}

DEMTYPES = sorted(list(PRODUCTS) + list(LOCAL_ELLIPSOIDAL))

#Copernicus tiles keep the native ESA grid, with longitude spacing that grows poleward of this latitude
COP_NATIVE_LAT = 50.0

def get_ot_apikey(variable_name='OT_API_KEY'):
    apikey = None
    if variable_name in os.environ:
        apikey=os.environ[variable_name]
    return apikey

def is_wgs84(crs):
    """True if the horizontal datum of crs is WGS84 without a stated realization (EPSG ensemble, PROJ or Esri definitions)"""
    datum = crs.geodetic_crs.datum.name.replace('_', ' ').lower()
    if datum in ('world geodetic system 1984 ensemble', 'world geodetic system 1984', 'wgs 1984', 'wgs 84', 'd wgs 1984'):
        return True
    return datum.startswith('unknown') and crs.geodetic_crs.ellipsoid.name == 'WGS 84'

def get_target_crs(demtype, bounds, proj=None, local_utm=False):
    """
    Determine the declared CRS of the delivered product and the CRS of the output DEM
    Parameters
    ------------
    demtype: str
        type of DEM (key of PRODUCTS or LOCAL_ELLIPSOIDAL)
    bounds: list
        geographic aoi extent in format (minx,miny,maxx,maxy)
    proj: str
        output horizontal CRS (2D), None for the horizontal CRS of the product
    local_utm: bool
        if True, use the local UTM zone for the output horizontal CRS, overrides proj
    Returns
    -----------
    crs: dict
        src: CRS declared for the delivered product (None to use the CRS of the delivered file)
        dst: CRS of the output DEM (None to keep the CRS of the delivered file)
        src_2d, dst_2d: horizontal CRS of the product and of the output (None as above)
        ellipsoidal: True if the output heights are ellipsoidal
        convert: True if geoid heights are converted to ellipsoidal heights
        reproject: True if the output horizontal CRS differs from the horizontal CRS of the product
    """
    from pyproj import CRS
    from pyproj.crs import CompoundCRS, ProjectedCRS

    convert = demtype in LOCAL_ELLIPSOIDAL
    product = PRODUCTS[LOCAL_ELLIPSOIDAL.get(demtype, demtype)]
    frame = product['frame']

    if local_utm:
        proj = get_utm_crs(bounds)
    dst_2d = CRS.from_user_input(proj) if proj is not None else None
    if dst_2d is not None and (len(dst_2d.axis_info) != 2 or dst_2d.is_compound):
        raise ValueError(f"Output CRS must be a 2D horizontal CRS, got '{dst_2d.name}'")

    if frame is None:
        #CRS of the delivered file is used as is, heights are not tagged
        return dict(src=None, dst=dst_2d, src_2d=None, dst_2d=dst_2d, ellipsoidal=False, convert=False,
                    reproject=dst_2d is not None)

    src_2d = CRS.from_user_input(frame)
    if dst_2d is None:
        dst_2d = src_2d
    elif frame == ITRF2014 and is_wgs84(dst_2d):
        #Output grids requested on WGS84 are rebuilt on ITRF2014, so that no horizontal datum shift is implied
        if dst_2d.is_geographic:
            dst_2d = src_2d
        else:
            dst_2d = ProjectedCRS(conversion=dst_2d.coordinate_operation, geodetic_crs=src_2d,
                                  cartesian_cs=dst_2d.coordinate_system,
                                  name=f"ITRF2014 / {dst_2d.coordinate_operation.name}")
    elif dst_2d.datum != src_2d.datum and not (is_wgs84(dst_2d) and is_wgs84(src_2d)):
        print(f"Warning: output horizontal datum '{dst_2d.datum.name}' differs from the product datum '{src_2d.datum.name}'.")
        print("The horizontal datum transformation is left to PROJ and no coordinate epoch is set.")

    vertical = product['vertical']
    if vertical is None:
        #Delivered heights are ellipsoidal
        ellipsoidal = True
        src_crs = src_2d.to_3d()
    else:
        ellipsoidal = convert
        vertical = CRS.from_user_input(vertical)
        src_crs = CompoundCRS(name=f"{src_2d.name} + {vertical.name}", components=[src_2d, vertical])

    if ellipsoidal:
        dst_crs = dst_2d.to_3d()
    else:
        dst_crs = CompoundCRS(name=f"{dst_2d.name} + {vertical.name}", components=[dst_2d, vertical])
    return dict(src=src_crs, dst=dst_crs, src_2d=src_2d, dst_2d=dst_2d, ellipsoidal=ellipsoidal, convert=convert,
                reproject=dst_2d != src_2d)

def check_vertical_transform(src_crs, dst_crs, bounds):
    """Raise if PROJ cannot apply its best transformation between src_crs and dst_crs (missing geoid grid)"""
    from pyproj.aoi import AreaOfInterest
    from pyproj.transformer import TransformerGroup
    aoi = AreaOfInterest(west_lon_degree=bounds[0], south_lat_degree=bounds[1], east_lon_degree=bounds[2], north_lat_degree=bounds[3])
    group = TransformerGroup(src_crs, dst_crs, always_xy=True, area_of_interest=aoi)
    if not group.best_available:
        raise RuntimeError(f"PROJ cannot apply the best transformation from '{src_crs.name}' to '{dst_crs.name}'.\n"
                           "A geoid grid is missing. Install the PROJ grids or enable network access (PROJ_NETWORK=ON).")

def get_utm_crs(bounds):
    """Return the EPSG code string of the local UTM zone (WGS84) for bounds (minx,miny,maxx,maxy) in degrees"""
    from pyproj.aoi import AreaOfInterest
    from pyproj.database import query_utm_crs_info
    info = query_utm_crs_info(datum_name='WGS 84', area_of_interest=AreaOfInterest(
        west_lon_degree=bounds[0], south_lat_degree=bounds[1], east_lon_degree=bounds[2], north_lat_degree=bounds[3]))
    if len(info) == 0:
        raise ValueError(f"No UTM zone found for bounds {bounds}")
    return f"{info[0].auth_name}:{info[0].code}"

def copernicus_tile_urls(tiles, bounds):
    """
    List the native Copernicus tiles on the public bucket that intersect bounds
    Tiles are 1 x 1 degree, named by the coordinates of the southwest corner. Tiles over open ocean do not exist.
    """
    from osgeo import gdal
    tile_dir, res, suffix = tiles
    urls = []
    for lat in range(math.floor(bounds[1]), math.ceil(bounds[3])):
        for lon in range(math.floor(bounds[0]), math.ceil(bounds[2])):
            ns = 'N' if lat >= 0 else 'S'
            ew = 'E' if lon >= 0 else 'W'
            name = f"Copernicus_DSM_{res}_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00{suffix}"
            url = f"/vsicurl/{BUCKET_URL}/{tile_dir}/{name}"
            if gdal.VSIStatL(url) is not None:
                urls.append(url)
    if len(urls) == 0:
        raise RuntimeError(f"No Copernicus tiles found on the public bucket for bounds {bounds}")
    return urls

def copernicus_mosaic(tiles, bounds, vrt_fn):
    """
    Build one mosaic VRT of the native Copernicus tiles around bounds
    One mosaic, so that the resampling kernel is not cut off at tile edges. Tiles in one latitude band share a grid.
    Where bounds span two bands, the mosaic uses the grid of the finer band, which is then read unchanged,
    and the coarser band is resampled to it.
    """
    from osgeo import gdal
    #Pad, so that the resampling kernel has neighbors when bounds lie near a tile edge
    pad = 0.05
    urls = copernicus_tile_urls(tiles, [bounds[0] - pad, bounds[1] - pad, bounds[2] + pad, bounds[3] + pad])
    info = []
    for url in urls:
        ds = gdal.Open(url)
        gt = ds.GetGeoTransform()
        info.append((gt[1], url, gt[0], gt[3], gt[0] + ds.RasterXSize * gt[1], gt[3] + ds.RasterYSize * gt[5], -gt[5]))
        ds = None
    #The grid comes from the finest tile that intersects the unpadded bounds. A finer tile that is only
    #in the padding supplies kernel neighbors; taking its grid would interpolate the requested area twice.
    #Tiles extend half a pixel past their 1 x 1 degree cell, so the test uses the cell (rounded extent):
    #a box with its edge on a band boundary does not intersect the neighbor tile across it.
    inside = [i for i in info if round(i[2]) < bounds[2] and round(i[4]) > bounds[0]
              and round(i[5]) < bounds[3] and round(i[3]) > bounds[1]]
    if len(inside) == 0:
        raise RuntimeError(f"No Copernicus tiles found on the public bucket for bounds {bounds}")
    res_x, _, x0, y0, _, _, res_y = min(inside, key=lambda i: i[0])
    #Neighboring tiles share their edge row or column, and where sources overlap the last one is read.
    #Tiles on the chosen grid go last, so their edge pixels are read unchanged. The others go coarsest first.
    info.sort(key=lambda i: (abs(i[0] - res_x) < 1e-12, -i[0]))
    eps = 1e-6
    minx = x0 + math.floor((min(i[2] for i in info) - x0) / res_x + eps) * res_x
    maxx = x0 + math.ceil((max(i[4] for i in info) - x0) / res_x - eps) * res_x
    maxy = y0 - math.floor((y0 - max(i[3] for i in info)) / res_y + eps) * res_y
    miny = y0 - math.ceil((y0 - min(i[5] for i in info)) / res_y - eps) * res_y
    ds = gdal.BuildVRT(vrt_fn, [i[1] for i in info], resolution='user', xRes=res_x, yRes=res_y,
                       outputBounds=[minx, miny, maxx, maxy], resampleAlg='cubic')
    ds = None
    return vrt_fn

def fetch_api(demtype, bounds, apikey, download_fn):
    """Request a window from the OpenTopography globaldem API and write the GeoTIFF to download_fn"""
    import requests
    params = dict(demtype=demtype, west=bounds[0], south=bounds[1], east=bounds[2], north=bounds[3],
                  outputFormat='GTiff', API_Key=apikey)
    #The request URL contains the API key. It is not printed, and it is removed from error messages.
    print(f"Requesting {demtype} from the OpenTopography API")
    try:
        response = requests.get(API_URL, params=params, timeout=600)
    except requests.RequestException as e:
        msg = str(e).replace(str(apikey), '<apikey>')
        raise RuntimeError(f"OpenTopography API request failed: {msg}") from None
    if response.status_code != 200:
        msg = response.text[:500].replace(str(apikey), '<apikey>')
        raise RuntimeError(f"OpenTopography API request failed with HTTP status {response.status_code}: {msg}")
    with open(download_fn, 'wb') as f:
        f.write(response.content)
    return download_fn

def get_window(bounds, origin_x, origin_y, res_x, res_y):
    """
    Pixel window (xoff, yoff, xsize, ysize) for bounds (minx,miny,maxx,maxy) on a north-up grid
    Matches the window returned by the OpenTopography API for the same bounds
    """
    eps = 1e-6
    xoff = math.floor((bounds[0] - origin_x) / res_x + eps)
    yoff = math.floor((origin_y - bounds[3]) / res_y + eps)
    xsize = max(1, round((bounds[2] - bounds[0]) / res_x))
    ysize = max(1, round((bounds[3] - bounds[1]) / res_y))
    return xoff, yoff, xsize, ysize

def use_native_tiles(product, bounds):
    """True for a Copernicus product with bounds that reach the latitudes where the native grid is not uniform"""
    return 'tiles' in product and max(abs(bounds[1]), abs(bounds[3])) >= COP_NATIVE_LAT

def fetch_bucket(product, bounds, download_fn):
    """
    Read a window from the OpenTopography public bucket, no API key needed
    Returns the source for the warp, True if the source is a mosaic of native tiles that still has to be cropped
    """
    from osgeo import gdal
    from pyproj import Transformer
    if use_native_tiles(product, bounds):
        #The global VRT (and the API) duplicate native columns poleward of 50 degrees. Resample the native tiles instead.
        print("Reading native Copernicus tiles from the OpenTopography public bucket")
        return copernicus_mosaic(product['tiles'], bounds, os.path.splitext(download_fn)[0] + '.vrt'), True
    url = f"/vsicurl/{BUCKET_URL}/{product['bucket']}"
    print(f"Reading {url}")
    ds = gdal.Open(url)
    gt = ds.GetGeoTransform()
    srs = ds.GetSpatialRef()
    if srs.IsProjected():
        #bounds are longitude and latitude, the grid is projected
        t = Transformer.from_crs('EPSG:4326', srs.ExportToWkt(), always_xy=True)
        bounds = t.transform_bounds(*bounds, densify_pts=21)
    xoff, yoff, xsize, ysize = get_window(bounds, gt[0], gt[3], gt[1], -gt[5])
    #Clip the window to the grid. A window that is moved instead would return a different area.
    x0, y0 = max(0, xoff), max(0, yoff)
    x1, y1 = min(ds.RasterXSize, xoff + xsize), min(ds.RasterYSize, yoff + ysize)
    if x1 <= x0 or y1 <= y0:
        raise RuntimeError(f"Bounds {list(bounds)} are outside of the extent of {url}")
    if (x0, y0, x1, y1) != (xoff, yoff, xoff + xsize, yoff + ysize):
        print("Warning: bounds extend beyond the extent of the product, output is clipped.")
    gdal.Translate(download_fn, ds, srcWin=[x0, y0, x1 - x0, y1 - y0])
    ds = None
    return download_fn, False

def get_dem(demtype, bounds, apikey=None, out_fn=None, proj=None, local_utm=False, output_res=None, source='auto'):
    """
    download a DEM of choice from OpenTopography World DEM
    ## first written by David Shean
    Parameters
    ------------
    demtype: str
        type of DEM to fetch (e.g., COP30, COP30_E, SRTMGL1, SRTMGL1_E, SRTMGL3 etc)
    bounds: list
        geographic aoi extent in format (minx,miny,maxx,maxy)
    apikey: str
        opentopography api key, needed for source 'api'
    out_fn: str
        path to output filename
    proj: str
        output DEM horizontal CRS, None for the horizontal CRS of the product
    local_utm: bool
        if True, will use local UTM projection for the output DEM, overrides proj
    output_res: numeric
        unused, GDAL determines the output resolution (https://github.com/uw-cryo/fetch_dem/issues/3)
    source: str
        'bucket' (OpenTopography public bucket, no API key), 'api' (OpenTopography API), or
        'auto' (bucket, then API if the bucket read fails and an API key is available)
    Returns
    -----------
    out_DEM: str
        path to output DEM
    """
    from osgeo import gdal, osr
    #GDAL and OSR errors are raised as exceptions here. ExceptionMgr (GDAL 3.7 and later) sets the exception state
    #for the calling thread only and restores it on return, so other threads that use GDAL are not affected.
    if hasattr(gdal, 'ExceptionMgr') and hasattr(osr, 'ExceptionMgr'):
        with gdal.ExceptionMgr(useExceptions=True), osr.ExceptionMgr(useExceptions=True):
            return _get_dem(demtype, bounds, apikey, out_fn, proj, local_utm, source)
    #Older GDAL: the exception state is global to the process. Concurrent calls from several threads are not safe.
    use_exceptions = gdal.GetUseExceptions()
    gdal.UseExceptions()
    try:
        return _get_dem(demtype, bounds, apikey, out_fn, proj, local_utm, source)
    finally:
        if not use_exceptions:
            gdal.DontUseExceptions()

def _get_dem(demtype, bounds, apikey, out_fn, proj, local_utm, source):
    from osgeo import gdal, osr

    if demtype not in DEMTYPES:
        raise ValueError(f"Unknown demtype '{demtype}', options are {DEMTYPES}")
    if source not in ('auto', 'bucket', 'api'):
        raise ValueError(f"Unknown source '{source}', options are 'auto', 'bucket', 'api'")
    bounds = [float(b) for b in bounds]
    if not (bounds[0] < bounds[2] and bounds[1] < bounds[3]):
        raise ValueError(f"Bounds must be (minx,miny,maxx,maxy) with minx < maxx and miny < maxy, got {bounds}")

    download_type = LOCAL_ELLIPSOIDAL.get(demtype, demtype)
    product = PRODUCTS[download_type]
    crs = get_target_crs(demtype, bounds, proj=proj, local_utm=local_utm)
    if crs['convert']:
        print(f"Ellipsoidal version of {download_type} is not provided by OpenTopography.")
        print("Will apply the geoid offset locally with PROJ.")
        #Without the geoid grid, PROJ would return the geoid heights unchanged
        check_vertical_transform(crs['src'], crs['dst'], bounds)

    if out_fn is None:
        out_fn = '{}.tif'.format(demtype)
    dirname = os.path.dirname(out_fn)
    if dirname == '':
        dirname = os.getcwd()
    if not os.path.exists(dirname):
        os.makedirs(dirname)

    with tempfile.TemporaryDirectory(dir=dirname, prefix='fetch_dem_') as tmpdir:
        download_fn = os.path.join(tmpdir, 'download.tif')
        warp_fn = os.path.join(tmpdir, 'warp.tif')
        crop = False
        src = None
        if source in ('auto', 'bucket'):
            try:
                src, crop = fetch_bucket(product, bounds, download_fn)
            except RuntimeError as e:
                if source == 'bucket' or apikey is None:
                    raise RuntimeError(f"Read from the OpenTopography public bucket failed: {e}\n"
                                       "An OpenTopography API key is needed to use the API instead.") from e
                print(f"Read from the OpenTopography public bucket failed: {e}")
        if src is None:
            if apikey is None:
                raise RuntimeError("Missing OpenTopography API key for source 'api'")
            if use_native_tiles(product, bounds):
                print("Warning: poleward of 50 degrees the API fills its uniform grid by duplicating native columns.")
            src = fetch_api(download_type, bounds, apikey, download_fn)

        ds = gdal.Open(src)
        src_nodata = ds.GetRasterBand(1).GetNoDataValue()
        file_srs = ds.GetSpatialRef()
        ds = None
        dst_nodata = src_nodata if src_nodata not in (None, 0) else -9999
        if src_nodata == 0:
            #A nodata value of 0 would mask valid elevations at sea level. 'None' tells the warp to ignore it.
            src_nodata = 'None'

        transformer_options = []
        if crs['src'] is None:
            #No CRS declared for this product, use the horizontal CRS of the delivered file
            src_wkt = file_srs.ExportToWkt()
            dst_wkt = crs['dst'].to_wkt() if crs['dst'] is not None else src_wkt
        elif crs['convert']:
            #Geoid heights to ellipsoidal heights
            src_wkt = crs['src'].to_wkt()
            dst_wkt = crs['dst'].to_wkt()
            transformer_options = ['ONLY_BEST=YES']
        elif crs['ellipsoidal']:
            src_wkt = crs['src'].to_wkt()
            dst_wkt = crs['dst'].to_wkt()
        else:
            #Heights stay on the geoid. Warp with the horizontal CRS only, so that a change of horizontal datum
            #cannot alter the heights. The compound CRS is written after the warp.
            src_wkt = crs['src_2d'].to_wkt()
            dst_wkt = crs['dst_2d'].to_wkt()

        #Float output, so that a geoid offset applied to an integer product is not rounded
        warp_kwargs = dict(srcSRS=src_wkt, dstSRS=dst_wkt, errorThreshold=0, srcNodata=src_nodata, dstNodata=dst_nodata,
                           outputType=gdal.GDT_Float32, transformerOptions=transformer_options,
                           creationOptions=['COMPRESS=LZW', 'TILED=YES', 'BIGTIFF=IF_SAFER'])
        if crs['reproject'] or crop:
            warp_kwargs['resampleAlg'] = 'cubic'
        else:
            #Output grid is the source grid, pixel values change only by the vertical offset (if any)
            warp_kwargs['resampleAlg'] = 'near'
        if crop and crs['reproject']:
            #Square output pixels at the resolution GDAL suggests for the native tiles
            vrt = gdal.Warp('', src, format='VRT', srcSRS=src_wkt, dstSRS=dst_wkt, errorThreshold=0)
            res = vrt.GetGeoTransform()[1]
            vrt = None
            warp_kwargs.update(outputBounds=bounds, outputBoundsSRS='EPSG:4326', xRes=res, yRes=res)
        elif crop:
            #Geographic output from native tiles: same pixel-centered grid as the global VRT and the API
            res = float(product['tiles'][1]) / 10.0 / 3600.0
            xoff, yoff, xsize, ysize = get_window(bounds, -180.0 - res / 2, 90.0 + res / 2, res, res)
            minx = -180.0 - res / 2 + xoff * res
            maxy = 90.0 + res / 2 - yoff * res
            warp_kwargs.update(outputBounds=[minx, maxy - ysize * res, minx + xsize * res, maxy], width=xsize, height=ysize)
        print(f"Source CRS: {crs['src'].name if crs['src'] is not None else 'as delivered'}")
        print(f"Output CRS: {crs['dst'].name if crs['dst'] is not None else 'as delivered'}")
        gdal.Warp(warp_fn, src, **warp_kwargs)

        sidecar_crs = None
        if crs['src'] is not None:
            file_crs = crs['dst']
            if crs['ellipsoidal'] and crs['dst_2d'].is_projected:
                #GeoTIFF cannot store a projected CRS with ellipsoidal heights. Store the 2D CRS in the file
                #and the 3D CRS in the .aux.xml sidecar, so that a file without its sidecar keeps a valid horizontal CRS.
                file_crs = crs['dst_2d']
                sidecar_crs = crs['dst']
            if crs['ellipsoidal']:
                vertical_note = f"ellipsoidal height, {crs['dst'].geodetic_crs.name}"
            else:
                vertical_note = crs['dst'].sub_crs_list[1].name
            if os.path.exists(warp_fn + '.aux.xml'):
                os.remove(warp_fn + '.aux.xml')
            srs = osr.SpatialReference()
            srs.ImportFromWkt(file_crs.to_wkt())
            ds = gdal.Open(warp_fn, gdal.GA_Update)
            ds.SetSpatialRef(srs)
            ds.SetMetadataItem('VERTICAL_REFERENCE', vertical_note)
            ds = None

        for fn in (out_fn, out_fn + '.aux.xml'):
            if os.path.exists(fn):
                print(f"Deleting existing file {fn}")
                os.remove(fn)
        os.replace(warp_fn, out_fn)
        if os.path.exists(warp_fn + '.aux.xml'):
            os.replace(warp_fn + '.aux.xml', out_fn + '.aux.xml')
        if sidecar_crs is not None:
            srs = osr.SpatialReference()
            srs.ImportFromWkt(sidecar_crs.to_wkt())
            #A GeoTIFF opened read-only stores a CRS set on it in the .aux.xml sidecar (PAM), not in the file
            ds = gdal.Open(out_fn, gdal.GA_ReadOnly)
            ds.SetSpatialRef(srs)
            ds = None
            #Check that the sidecar holds the 3D CRS: reopen and compare
            ds = gdal.Open(out_fn, gdal.GA_ReadOnly)
            stored = ds.GetSpatialRef()
            ds = None
            if stored is not None and stored.GetAxesCount() == 3 and stored.IsSame(srs):
                print(f"The 3D CRS of {out_fn} is stored in {out_fn}.aux.xml. Keep the two files together.")
            else:
                print(f"Warning: the 3D CRS was not stored in {out_fn}.aux.xml (GDAL_PAM_ENABLED=NO?). "
                      f"{out_fn} has the horizontal CRS only.")
    return out_fn
