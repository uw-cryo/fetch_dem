#! /usr/bin/env python

import os, sys
import argparse
import geopandas as gpd
import rasterio 
import rasterio.warp
from fetch_dem import opentopo_utils

def get_parser():
        parser = argparse.ArgumentParser(description="utility to download global DEMs from opentopo API for a given extent")
        dem_options = opentopo_utils.DEMTYPES
        parser.add_argument('-demtype',type=str,default='COP30', choices=dem_options, \
                help='Select the DEM intended to be downloaded, postfix "_E" refers to ellipsoidal heights: ITRF2014 for the Copernicus DEMs, WGS84 for the others (default: %(default)s)')
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument('-extent',help="Bounding box extent in single quotes as 'minx miny maxx maxy' in EPSG:4326 (latitude and longitude)",
            type=str,required=False,default=None)
        group.add_argument('-vector_fn',help='Vector dataset filename specifying desired extent.',
            type=str,required=False,default=None)
        group.add_argument('-raster_fn',help='Raster dataset filename specifying desired extent.',
            type=str,required=False,default=None)
        parser.add_argument('-pad',help='Pad bounds (deg)',type=float,default=0,required=False)
        parser.add_argument('-apikey',help='OpenTopography API key, needed for -source api. Read from the OT_API_KEY environment variable if not provided.',default=None,type=str,required=False)
        parser.add_argument('-source',type=str,default='auto',choices=['auto','bucket','api'],
                help='Data source: OpenTopography public bucket (no API key), OpenTopography API, or auto to try the bucket and then the API (default: %(default)s)')
        parser.add_argument('-out_fn',help='Desired output filename (default: <demtype>.tif in the current directory)',type=str,default=None)
        parser.add_argument('-local_utm',help='Use local UTM projection for the output DEM (default: %(default)s)',action='store_true')
        parser.add_argument('-out_proj',type=str,default=None,help='Output EPSG code for horizontal CRS (e.g., EPSG:4326, EPSG:32610); if non-local UTM CRS is desired. In case "-local_utm" or this option is not selected, will default to the horizontal CRS of the product')
        return parser


def main():
    parser = get_parser()
    args = parser.parse_args()
    if args.extent is not None:
        extent = args.extent.replace(',',' ').split()
        if len(extent) != 4:
            sys.exit(f"-extent needs four values 'minx miny maxx maxy', got '{args.extent}'")
        minx,miny,maxx,maxy = extent
    else:
        #Can likely clean this up to automatically determine if raster or vector fn was provided
        if args.vector_fn is not None:
            if os.path.exists(args.vector_fn):
                bounds = gpd.read_file(args.vector_fn).to_crs('EPSG:4326')
                minx,miny,maxx,maxy = bounds.total_bounds
            else:
                sys.exit(f"Input file not found: {args.vector_fn}")
        elif args.raster_fn is not None:
            if os.path.exists(args.raster_fn):
                with rasterio.open(args.raster_fn) as dataset:
                    bounds = dataset.bounds
                    bounds = rasterio.warp.transform_bounds(dataset.crs, 'EPSG:4326', *bounds)
                    minx,miny,maxx,maxy = bounds
            else:
                sys.exit(f"Input file not found: {args.raster_fn}")
    bounds = [float(minx),float(miny),float(maxx),float(maxy)]
    bounds = [bounds[0] - args.pad, bounds[1] - args.pad, bounds[2] + args.pad, bounds[3] + args.pad]
    print(bounds)
    if args.apikey is None:
        #Attempt to read from OT_API_KEY environmental variable
        args.apikey = opentopo_utils.get_ot_apikey()
        if args.apikey is None and args.source == 'api':
            sys.exit("\nMissing OpenTopography API key.\nFor convenience, can set OT_API_KEY environmental variable, which will be read automatically.\nSee https://opentopography.org/blog/introducing-api-keys-access-opentopography-global-datasets for details.")
    try:
        out_fn = opentopo_utils.get_dem(demtype=args.demtype, bounds=bounds, apikey=args.apikey, out_fn=args.out_fn, local_utm = args.local_utm, proj=args.out_proj, source=args.source)
    except (RuntimeError, ValueError) as e:
        sys.exit(f"\n{e}")
    print(f"Wrote {out_fn}")

if __name__=="__main__":
    main()
