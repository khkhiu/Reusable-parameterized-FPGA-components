"""
fetch_tiles.py: cut real Sentinel-2 L2A tile pairs for the pipeline.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
import warnings
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "model"))
import reference_model as rm  # noqa: E402

STAC_URL = "https://earth-search.aws.element84.com/v1"
COLLECTION = "sentinel-2-l2a"
ASSET = {3: "green", 4: "red", 8: "nir"}  # Sentinel-2 band -> Earth Search asset key
SCL_ASSET = "scl"
RES = 10  # m, the pipeline's grid
T = rm.TILE_W  # 256

HAZARDS = {  # hazard -> (config, default registers)
    "landslide": (rm.CfgLandslide16, rm.landslide_defaults),
    "flood": (rm.CfgFlood16, rm.flood_defaults),
}

GDAL_ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", AWS_NO_SIGN_REQUEST="YES",
                CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.TIF", GDAL_HTTP_MAX_RETRY="4",
                GDAL_HTTP_RETRY_DELAY="1")


# catalogue
class StacCatalog:
    """Earth Search through pystac-client. Items are returned as plain dicts."""

    def __init__(self, url=STAC_URL):
        from pystac_client import Client
        self.client = Client.open(url)

    def search(self, bbox, start, end):
        s = self.client.search(collections=[COLLECTION], bbox=bbox,
                               datetime=f"{start}/{end}", max_items=500)
        return [i.to_dict() for i in s.items()]

    def get(self, item_id):
        items = list(self.client.search(collections=[COLLECTION], ids=[item_id]).items())
        if not items:
            raise KeyError(f"{item_id} not found in {COLLECTION}")
        return items[0].to_dict()


# item helpers
def l2a_offset(item):
    """L2A DN offset (0 or 1000) from the band assets' own raster metadata.

    Earth Search states it per asset: reflectance = DN * scale + offset, so the
    DN offset is -offset / scale (offset -0.1 at scale 1e-4 is 1000). Flags such
    as earthsearch:boa_offset_applied have changed meaning over time, so they are
    only cross-checked, never trusted.
    """
    vals = set()
    for band, key in ASSET.items():
        rb = item["assets"][key].get("raster:bands", [{}])[0]
        vals.add(int(round(-rb.get("offset", 0.0) / rb.get("scale", 1e-4))))
    if len(vals) != 1:
        raise ValueError(f"{item['id']}: bands disagree on the L2A offset: {sorted(vals)}")
    off = vals.pop()
    if off not in (0, 1000):
        raise ValueError(f"{item['id']}: unexpected L2A offset {off}")
    pb = item["properties"].get("s2:processing_baseline")
    if pb is not None and off != (1000 if float(pb) >= 4.0 else 0):
        warnings.warn(f"{item['id']}: offset {off} but processing baseline {pb}")
    return off


def item_date(item):
    return item["properties"]["datetime"][:10]


def check_pair(t1, t2):
    p1, p2 = t1["properties"], t2["properties"]
    if p1.get("grid:code") != p2.get("grid:code"):
        raise ValueError(f"dates are on different MGRS tiles: {p1.get('grid:code')} vs {p2.get('grid:code')}")
    if item_date(t1) >= item_date(t2):
        raise ValueError("t1 must be before t2")
    b1, b2 = p1.get("s2:processing_baseline"), p2.get("s2:processing_baseline")
    if b1 != b2:
        warnings.warn(f"processing baselines differ ({b1} vs {b2}): Sen2Cor versions and the "
                      "SCL classifier differ between dates")

# geometry
def grid_for(ds10, ds20, aoi, aoi_crs="EPSG:4326"):
    """Tile grid over the AOI, on the 10 m raster, aligned so each tile starts on
    a 20 m pixel (2x2 blocks of 10 m pixels line up with one SCL pixel).

    aoi is (minx, miny, maxx, maxy) in aoi_crs (lon/lat by default). A lon/lat box
    reprojected to UTM grows a little, because the grids are rotated; harmless.
    Returns (col0, row0, n_rows, n_cols) in 10 m pixel units.
    """
    from rasterio.warp import transform_bounds
    t10, t20 = ds10.transform, ds20.transform
    if not (math.isclose(t10.a, RES) and math.isclose(t20.a, 2 * RES)):
        raise ValueError("unexpected pixel sizes")
    if not (math.isclose(t10.c, t20.c) and math.isclose(t10.f, t20.f)):
        raise ValueError("10 m and 20 m rasters don't share an origin")
    minx, miny, maxx, maxy = transform_bounds(aoi_crs, ds10.crs, *aoi, densify_pts=21)
    col0 = max(0, math.ceil((minx - t10.c) / RES))
    row0 = max(0, math.ceil((t10.f - maxy) / RES))
    col1 = min(ds10.width, math.floor((maxx - t10.c) / RES))
    row1 = min(ds10.height, math.floor((t10.f - miny) / RES))
    col0 += col0 % 2
    row0 += row0 % 2
    nc, nr = (col1 - col0) // T, (row1 - row0) // T
    if nr < 1 or nc < 1:
        raise ValueError("AOI is smaller than one tile, or outside the scene")
    return col0, row0, nr, nc


def aoi_of(scene):
    """(box, crs) of a scene's area of interest: aoi_lonlat, or aoi plus aoi_crs."""
    if "aoi_lonlat" in scene:
        return scene["aoi_lonlat"], "EPSG:4326"
    return scene["aoi"], scene["aoi_crs"]


def read_block(href, col, row, w, h):
    import rasterio
    from rasterio.windows import Window
    with rasterio.Env(**GDAL_ENV), rasterio.open(href) as ds:
        return ds.read(1, window=Window(col, row, w, h), boundless=False)


def open_pair(href10, href20):
    import rasterio
    with rasterio.Env(**GDAL_ENV):
        return rasterio.open(href10), rasterio.open(href20)



