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

# Hazards without a pipeline config yet (burn arrives with R2) can still be searched and picked.
# Their dates are judged on cloud classes only: whether SCL calls burned ground dark area or cloud
# shadow is the open question scl_check.py answers, so those classes mustn't decide which dates win.
INVALID_CLOUD_ONLY = sum(1 << c for c in (rm.SclClass.NO_DATA, rm.SclClass.SATURATED,
                                          rm.SclClass.CLOUD_MED, rm.SclClass.CLOUD_HIGH,
                                          rm.SclClass.CIRRUS))


def search_invalid(hazard):
    """Invalid-class mask used to judge how clear the AOI is on a candidate date."""
    if hazard in HAZARDS:
        cfg, defaults = HAZARDS[hazard]
        return defaults(cfg).invalid_classes
    return INVALID_CLOUD_ONLY

GDAL_ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", AWS_NO_SIGN_REQUEST="YES",
                CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.TIF",
                GDAL_HTTP_MAX_RETRY="5", GDAL_HTTP_RETRY_DELAY="2",
                GDAL_HTTP_CONNECTTIMEOUT="30",  # seconds; without these a stalled
                GDAL_HTTP_TIMEOUT="120",        # connection can hang forever
                GDAL_HTTP_MERGE_CONSECUTIVE_RANGES="YES", GDAL_HTTP_MULTIPLEX="YES",
                GDAL_HTTP_VERSION="2", VSI_CACHE="TRUE")
WORKERS = 8  # parallel window downloads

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
class AoiOutsideScene(ValueError):
    """The AOI is not fully inside a scene's raster."""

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
    left, top = t10.c, t10.f
    right, bottom = left + ds10.width * RES, top - ds10.height * RES
    out = {"west": left - minx, "east": maxx - right, "south": bottom - miny, "north": maxy - top}
    out = {k: v for k, v in out.items() if v > 0}
    if out:
        sides = ", ".join(f"{k} by {v:.0f} m" for k, v in out.items())
        raise AoiOutsideScene(f"AOI extends past the scene edge ({sides}). Sentinel-2 tiles overlap "
                              "their neighbours, so try 'pick', which checks every tile covering the "
                              "AOI, or shrink the AOI")
    col0 = math.ceil((minx - left) / RES)
    row0 = math.ceil((top - maxy) / RES)
    col1 = math.floor((maxx - left) / RES)
    row1 = math.floor((top - miny) / RES)
    col0 += col0 % 2
    row0 += row0 % 2
    nc, nr = (col1 - col0) // T, (row1 - row0) // T
    if nr < 1 or nc < 1:
        raise ValueError(f"AOI is smaller than one {T} x {T} tile ({T * RES / 1000:.2f} km)")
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

def download(jobs, workers=WORKERS):
    """Read several windows in parallel, printing a line as each finishes.
    jobs: {key: (href, col, row, w, h)} -> {key: array}."""
    import time
    from concurrent.futures import ThreadPoolExecutor, as_completed
    t0 = time.monotonic()
    out = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(read_block, *args): key for key, args in jobs.items()}
        print(f"  downloading {len(jobs)} windows ...", flush=True)
        for n, f in enumerate(as_completed(futs), 1):
            key = futs[f]
            out[key] = f.result()
            d, band = key
            label = "SCL" if band == "scl" else f"B{band:02d}"
            mb = out[key].nbytes / 1e6
            print(f"  [{n}/{len(jobs)}] T{d + 1} {label}: {out[key].shape[1]} x {out[key].shape[0]} px, "
                  f"{mb:.1f} MB decoded, {time.monotonic() - t0:.0f} s elapsed", flush=True)
    return out



def open_pair(href10, href20):
    import rasterio
    with rasterio.Env(**GDAL_ENV):
        return rasterio.open(href10), rasterio.open(href20)

# search
def assess(scene, catalog, max_cloud=80.0, local=True):
    """Candidate items for the event window, sorted by date. For each: the share of
    hazard-valid SCL pixels inside the AOI (what matters, not tile-wide cloud), or
    None if it wasn't checked, whether the AOI fits inside the item's scene, and
    whether the item's files could be opened at all (some older items point to
    requester-pays JPEG 2000 files, which need AWS credentials)."""
    box, crs = aoi_of(scene)
    if crs != "EPSG:4326":
        from rasterio.warp import transform_bounds
        box = transform_bounds(crs, "EPSG:4326", *box, densify_pts=21)
    items = catalog.search(list(box), scene["search"]["start"], scene["search"]["end"])
    items.sort(key=lambda i: (i["properties"]["datetime"], i["id"]))
    from rasterio.errors import RasterioIOError
    inv = search_invalid(scene["hazard"])
    rows = []
    for it in items:
        cloud = it["properties"].get("eo:cloud_cover", float("nan"))
        valid, inside, readable = None, None, None
        if local and cloud <= max_cloud:
            try:
                ds10, ds20 = open_pair(it["assets"]["nir"]["href"], it["assets"][SCL_ASSET]["href"])
                readable = True
            except RasterioIOError:
                rows.append({"item": it, "valid": None, "inside": None, "readable": False})
                continue
            try:
                with ds10, ds20:
                    c0, r0, nr, nc = grid_for(ds10, ds20, *aoi_of(scene))
                inside = True
            except AoiOutsideScene:
                inside = False
            if inside:
                scl = read_block(it["assets"][SCL_ASSET]["href"], c0 // 2, r0 // 2, nc * T // 2, nr * T // 2)
                valid = float(rm.c3_mask_full(scl, np.full_like(scl, rm.SclClass.VEGETATION), inv).mean())
        rows.append({"item": it, "valid": valid, "inside": inside, "readable": readable})
    return rows


def cmd_search(scene, name, catalog, max_cloud=80.0, local=True):
    rows = assess(scene, catalog, max_cloud, local)
    end = scene.get("event_end", scene["event_date"])
    print(f"{name}: {len(rows)} items, event {scene['event_date']}"
          + (f" to {end}" if end != scene["event_date"] else ""))
    print(f"{'id':28s} {'date':10s} {'base':6s} {'tile cloud':>10s} {'AOI valid':>9s}")
    marked = False
    for r in rows:
        it, p = r["item"], r["item"]["properties"]
        valid = ("not readable" if r.get("readable") is False else
                 "AOI not inside" if r["inside"] is False else
                 "-" if r["valid"] is None else f"{r['valid']:.1%}")
        mark = ""
        if not marked and item_date(it) > end:
            mark, marked = "  <- first image after the event", True
        print(f"{it['id']:28s} {item_date(it):10s} {p.get('s2:processing_baseline', '?'):6s} "
              f"{p.get('eo:cloud_cover', float('nan')):10.1f} {valid:>9s}{mark}")
    n_bad = sum(1 for r in rows if r.get("readable") is False)
    if n_bad:
        print(f"{n_bad} item(s) not readable: they point to requester-pays JPEG 2000 files "
              "(needs AWS credentials), so pick skips them")
    return rows


# pick
def choose_pair(rows, event_date, min_valid=0.9, event_end=None):
    """Best (t1, t2) from assessed rows, or raise with the reason.

    Both images must be on the same MGRS tile and processing baseline, contain the
    whole AOI and have at least min_valid of the AOI hazard-valid. t1 is strictly
    before the event date and t2 strictly after event_end (default: the event date;
    an image taken on that day may predate the event). Events that last weeks, such
    as fires, set event_end so t2 isn't caught mid-event. Within each (tile, baseline) group the latest good t1
    and earliest good t2 are taken, to keep seasonal change out. Across groups the
    newest baseline wins, then the shortest gap.
    """
    from datetime import date
    groups = {}
    for r in rows:
        if r["inside"] and r["valid"] is not None:
            p = r["item"]["properties"]
            groups.setdefault((p.get("grid:code"), p.get("s2:processing_baseline", "")), []).append(r)
    if not groups:
        n_bad = sum(1 for r in rows if r.get("readable") is False)
        why = (f" ({n_bad} of {len(rows)} images could not be opened: older items can point to "
               "requester-pays JPEG 2000 files)" if n_bad else "")
        raise ValueError(f"no readable image contains the whole AOI{why}. Widen the search "
                         "window, or choose an event from a period with free COG items")
    best, near_misses = None, []
    for (grid, base), rs in groups.items():
        pre = [r for r in rs if item_date(r["item"]) < event_date]
        post = [r for r in rs if item_date(r["item"]) > (event_end or event_date)]
        good_pre = [r for r in pre if r["valid"] >= min_valid]
        good_post = [r for r in post if r["valid"] >= min_valid]
        if not (good_pre and good_post):
            for side, cand in (("before", pre), ("after", post)):
                if cand:
                    c = max(cand, key=lambda r: r["valid"])
                    near_misses.append(f"{grid} baseline {base}: clearest {side} the event is "
                                       f"{c['item']['id']} at {c['valid']:.1%}")
            continue
        t1 = max(good_pre, key=lambda r: item_date(r["item"]))
        t2 = min(good_post, key=lambda r: item_date(r["item"]))
        gap = (date.fromisoformat(item_date(t2["item"])) - date.fromisoformat(item_date(t1["item"]))).days
        key = (float(base or 0), -gap)
        if best is None or key > best[0]:
            best = (key, t1, t2, gap, grid, base)
    if best is None:
        raise ValueError(f"no pair reaches {min_valid:.0%} valid AOI on both dates; "
                         + "; ".join(near_misses) + ". Widen the search window or lower --min-valid")
    _, t1, t2, gap, grid, base = best
    return t1, t2, gap, grid, base

def cmd_pick(scene, name, catalog, scenes_path=None, min_valid=0.9, max_cloud=80.0):
    """Propose a pre/post pair for the event; with scenes_path, pin it in scenes.json."""
    rows = assess(scene, catalog, max_cloud, local=True)
    win = f"{scene['search']['start']} to {scene['search']['end']}"
    print(f"{name}: searched {win}, {len(rows)} images, event {scene['event_date']}")
    try:
        t1, t2, gap, grid, base = choose_pair(rows, scene["event_date"], min_valid,
                                              scene.get("event_end"))
    except ValueError as e:
        msg = str(e).replace("; ", "\n  ").replace(". Widen", ".\nWiden")
        raise SystemExit(f"{name}: {msg}\n(search window in scenes.json: {win})")
    i1, i2 = t1["item"], t2["item"]
    note = (f"Picked by 'fetch_tiles.py pick' (min valid {min_valid:.0%}): {grid}, baseline {base}, "
            f"{item_date(i1)} -> {item_date(i2)} ({gap} days), AOI valid {t1['valid']:.1%} and "
            f"{t2['valid']:.1%}")
    print(f"{name}: t1 {i1['id']}  t2 {i2['id']}\n  {note}")
    if (scene.get("t1"), scene.get("t2")) not in ((None, None), (i1["id"], i2["id"])):
        print(f"  currently pinned: {scene.get('t1')}  {scene.get('t2')}")
    if scenes_path:
        scenes = json.loads(Path(scenes_path).read_text())
        scenes[name].update({"t1": i1["id"], "t2": i2["id"], "choice_note": note})
        Path(scenes_path).write_text(json.dumps(scenes, indent=1, ensure_ascii=False) + "\n")
        print(f"  pinned in {scenes_path}")
    return i1["id"], i2["id"]


# fetch
def cmd_fetch(scene, name, catalog, out_root):
    if not (scene.get("t1") and scene.get("t2")):
        raise SystemExit(f"{name}: no t1/t2 pinned in scenes.json. Run 'fetch_tiles.py pick {name} --write'")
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
    jobs = {}
    for d, it in enumerate((t1, t2)):
        for band, key in ASSET.items():
            jobs[(d, band)] = (it["assets"][key]["href"], c0, r0, W, H)
        jobs[(d, "scl")] = (it["assets"][SCL_ASSET]["href"], c0 // 2, r0 // 2, W // 2, H // 2)
    blocks = download(jobs)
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
    ap.add_argument("command", choices=["search", "pick", "fetch", "summary"])
    ap.add_argument("events", nargs="*", help="event names in scenes.json (default: all)")
    ap.add_argument("--scenes", default=str(HERE / "scenes.json"))
    ap.add_argument("--out", default=str(HERE / "crops"))
    ap.add_argument("--max-cloud", type=float, default=80.0,
                    help="search: skip the AOI check for items cloudier than this (tile-wide %%)")
    ap.add_argument("--no-local", action="store_true", help="search: skip the AOI check")
    ap.add_argument("--min-valid", type=float, default=0.9,
                    help="pick: least share of the AOI that must be valid on each date (default 0.9)")
    ap.add_argument("--write", action="store_true", help="pick: pin the chosen pair in scenes.json")
    a = ap.parse_args(argv)
    scenes = json.loads(Path(a.scenes).read_text())
    events = a.events or list(scenes)
    for e in events:
        if e not in scenes:
            ap.error(f"unknown event {e}; known: {', '.join(scenes)}")
    if a.command in ("fetch", "summary"):
        skip = [e for e in events if scenes[e]["hazard"] not in HAZARDS]
        for e in skip:
            print(f"{e}: skipped, no pipeline config for hazard '{scenes[e]['hazard']}' yet "
                  "(burn arrives with R2; for now use scl_check.py)")
        events = [e for e in events if e not in skip]
    if a.command == "summary":
        for e in events:
            files = sorted((Path(a.out) / e).glob("*.npz"))
            summarise(e, scenes[e]["hazard"], files, Path(a.out) / e / "index.csv")
        return 0
    if not events:
        return 0
    catalog = StacCatalog()
    for e in events:
        if a.command == "search":
            cmd_search(scenes[e], e, catalog, a.max_cloud, not a.no_local)
        elif a.command == "pick":
            cmd_pick(scenes[e], e, catalog, a.scenes if a.write else None, a.min_valid, a.max_cloud)
        else:
            cmd_fetch(scenes[e], e, catalog, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
