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

# search
def cmd_search(scene, name, catalog, max_cloud=80.0, local=True):
    """Candidate items for the event window, sorted by date, with the share of
    hazard-valid SCL pixels inside the AOI (what matters, not tile-wide cloud)."""
    box, crs = aoi_of(scene)
    if crs != "EPSG:4326":
        from rasterio.warp import transform_bounds
        box = transform_bounds(crs, "EPSG:4326", *box, densify_pts=21)
    items = catalog.search(list(box), scene["search"]["start"], scene["search"]["end"])
    items.sort(key=lambda i: (i["properties"]["datetime"], i["id"]))
    inv = HAZARDS[scene["hazard"]][1](HAZARDS[scene["hazard"]][0]).invalid_classes
    print(f"{name}: {len(items)} items, event {scene['event_date']}")
    print(f"{'id':28s} {'date':10s} {'base':6s} {'tile cloud':>10s} {'AOI valid':>9s}")
    rows, marked = [], False
    for it in items:
        p = it["properties"]
        cloud = p.get("eo:cloud_cover", float("nan"))
        valid = float("nan")
        if local and cloud <= max_cloud:
            ds10, ds20 = open_pair(it["assets"]["nir"]["href"], it["assets"][SCL_ASSET]["href"])
            with ds10, ds20:
                c0, r0, nr, nc = grid_for(ds10, ds20, *aoi_of(scene))
            scl = read_block(it["assets"][SCL_ASSET]["href"], c0 // 2, r0 // 2, nc * T // 2, nr * T // 2)
            valid = float(rm.c3_mask_full(scl, np.full_like(scl, rm.SclClass.VEGETATION), inv).mean())
        mark = ""
        if not marked and item_date(it) >= scene["event_date"]:
            mark, marked = "  <- first image after the event", True
        rows.append((it, valid))
        print(f"{it['id']:28s} {item_date(it):10s} {p.get('s2:processing_baseline', '?'):6s} "
              f"{cloud:10.1f} {valid:9.1%}{mark}")
    return rows


# fetch
def cmd_fetch(scene, name, catalog, out_root):
    t1, t2 = catalog.get(scene["t1"]), catalog.get(scene["t2"])
    check_pair(t1, t2)
    offs = [l2a_offset(t1), l2a_offset(t2)]
    ds10, ds20 = open_pair(t1["assets"]["nir"]["href"], t1["assets"][SCL_ASSET]["href"])
    with ds10, ds20:
        c0, r0, nr, nc = grid_for(ds10, ds20, *aoi_of(scene))
        crs, tr = ds10.crs.to_string(), ds10.transform
    for other in (t2,):  # same MGRS tile should mean same grid; make sure
        o10, o20 = open_pair(other["assets"]["nir"]["href"], other["assets"][SCL_ASSET]["href"])
        with o10, o20:
            if o10.crs.to_string() != crs or tuple(o10.transform)[:6] != tuple(tr)[:6]:
                raise ValueError("the two dates are on different grids")
    W, H = nc * T, nr * T
    print(f"{name}: {nr} x {nc} tiles of {T} x {T}, origin col {c0} row {r0} of {crs}, "
          f"offsets {offs}")
    blocks = {}
    for d, it in enumerate((t1, t2)):
        for band, key in ASSET.items():
            blocks[(d, band)] = read_block(it["assets"][key]["href"], c0, r0, W, H)
        blocks[(d, "scl")] = read_block(it["assets"][SCL_ASSET]["href"], c0 // 2, r0 // 2, W // 2, H // 2)
    out = Path(out_root) / name
    out.mkdir(parents=True, exist_ok=True)
    files = []
    for r in range(nr):
        for c in range(nc):
            ys, xs = slice(r * T, (r + 1) * T), slice(c * T, (c + 1) * T)
            ys2, xs2 = slice(r * T // 2, (r + 1) * T // 2), slice(c * T // 2, (c + 1) * T // 2)
            arrays = {f"B{b:02d}": np.stack([blocks[(d, b)][ys, xs] for d in (0, 1)]).astype(np.uint16)
                      for b in ASSET}
            arrays["SCL"] = np.stack([blocks[(d, "scl")][ys2, xs2] for d in (0, 1)]).astype(np.uint8)
            arrays["l2a_offset"] = np.array(offs, np.int32)
            col, row = c0 + c * T, r0 + r * T
            meta = {"event": name, "hazard": scene["hazard"], "tile_row": r, "tile_col": c,
                    "items": [t1["id"], t2["id"]], "dates": [item_date(t1), item_date(t2)],
                    "processing_baseline": [t1["properties"].get("s2:processing_baseline"),
                                            t2["properties"].get("s2:processing_baseline")],
                    "crs": crs, "pixel_col": col, "pixel_row": row,
                    "ul_xy": [tr.c + col * RES, tr.f - row * RES], "res_m": RES}
            arrays["meta"] = np.array(json.dumps(meta))
            f = out / f"{name}_r{r}_c{c}.npz"
            np.savez_compressed(f, **arrays)
            files.append(f)
    summarise(name, scene["hazard"], files, out / "index.csv")
    return files

# first look
def crop_sha256(z):
    h = hashlib.sha256()
    for k in ("B03", "B04", "B08", "SCL", "l2a_offset"):
        h.update(np.ascontiguousarray(z[k]).tobytes())
    return h.hexdigest()


def summarise(name, hazard, files, index_path):
    """Run the reference model on every crop with the hazard's default registers."""
    cfg, defaults = HAZARDS[hazard]
    route = rm.ROUTE_LANDSLIDE if hazard == "landslide" else rm.ROUTE_FLOOD
    rows = []
    for f in sorted(files):
        z = np.load(f)
        regs = defaults(cfg)
        regs.l2a_offset = [int(v) for v in z["l2a_offset"]]
        dn = np.stack([[z[f"B{route[0]:02d}"][d], z[f"B{route[1]:02d}"][d]] for d in (0, 1)])
        res = rm.run_pipeline(cfg, regs, dn, z["SCL"])
        ok = [float(rm.c3_mask_full(rm.u_upsample_scl(z["SCL"][d]),
                                    np.full((T, T), rm.SclClass.VEGETATION), regs.invalid_classes).mean())
              for d in (0, 1)]
        meta = json.loads(str(z["meta"]))
        t = res["tile"]
        rows.append({"file": f.name, "row": meta["tile_row"], "col": meta["tile_col"],
                     "valid_t1": f"{ok[0]:.3f}", "valid_t2": f"{ok[1]:.3f}",
                     "flag": rm.TileFlag(t.flag).name, "change_count": t.change_count,
                     "valid_count": t.valid_count,
                     "change_frac": f"{t.change_count / t.valid_count:.4f}" if t.valid_count else "",
                     "sha256": crop_sha256(z)})
    with open(index_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    flags = [r["flag"] for r in rows]
    print(f"{name}: {len(rows)} tiles: " + ", ".join(f"{k} {flags.count(k)}" for k in
                                                    ("CHANGE", "NO_CHANGE", "INSUFFICIENT")))
    for r in rows:
        if r["flag"] == "CHANGE":
            print(f"  r{r['row']} c{r['col']}: change {r['change_count']} of {r['valid_count']} valid")
    return rows


# CLI
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["search", "fetch", "summary"])
    ap.add_argument("events", nargs="*", help="event names in scenes.json (default: all)")
    ap.add_argument("--scenes", default=str(HERE / "scenes.json"))
    ap.add_argument("--out", default=str(HERE / "crops"))
    ap.add_argument("--max-cloud", type=float, default=80.0,
                    help="search: skip the AOI check for items cloudier than this (tile-wide %%)")
    ap.add_argument("--no-local", action="store_true", help="search: skip the AOI check")
    a = ap.parse_args(argv)
    scenes = json.loads(Path(a.scenes).read_text())
    events = a.events or list(scenes)
    for e in events:
        if e not in scenes:
            ap.error(f"unknown event {e}; known: {', '.join(scenes)}")
    if a.command == "summary":
        for e in events:
            files = sorted((Path(a.out) / e).glob("*.npz"))
            summarise(e, scenes[e]["hazard"], files, Path(a.out) / e / "index.csv")
        return 0
    catalog = StacCatalog()
    for e in events:
        if a.command == "search":
            cmd_search(scenes[e], e, catalog, a.max_cloud, not a.no_local)
        else:
            cmd_fetch(scenes[e], e, catalog, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())


