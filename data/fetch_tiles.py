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


