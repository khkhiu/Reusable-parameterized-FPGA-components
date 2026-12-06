"""
Cut real Sentinel-2 L2A tile pairs for the pipeline.
"""

from __future__ import annotations
import argparse, csv, hashlib, json, math, sys, time, warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
import numpy as np
import rasterio
from rasterio.errors import RasterioIOError
from rasterio.warp import transform_bounds
from rasterio.windows import Window

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "model"))
import reference_model as rm  # noqa: E402

STAC_URL, COLLECTION = "https://earth-search.aws.element84.com/v1", "sentinel-2-l2a"
ASSET = {3: "green", 4: "red", 8: "nir"}  # Sentinel-2 band -> Earth Search asset
SCL_ASSET = "scl"
RES, T = 10, rm.TILE_W  # m, px
HAZARDS = {"landslide": (rm.CfgLandslide16, rm.landslide_defaults),  # hazard -> (config, registers)
           "flood": (rm.CfgFlood16, rm.flood_defaults)}
# Hazards without a config yet (burn) judge dates on cloud only: whether burned ground reads as
# dark or shadow is what scl_check.py answers, so those classes mustn't pick the dates.
S = rm.SclClass
INVALID_CLOUD_ONLY = rm.class_mask(S.NO_DATA, S.SATURATED, S.CLOUD_MED, S.CLOUD_HIGH, S.CIRRUS)
GDAL_ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", AWS_NO_SIGN_REQUEST="YES",
                CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.TIF", GDAL_HTTP_MAX_RETRY="5",
                GDAL_HTTP_RETRY_DELAY="2", GDAL_HTTP_CONNECTTIMEOUT="30", GDAL_HTTP_TIMEOUT="120",
                GDAL_HTTP_MERGE_CONSECUTIVE_RANGES="YES", GDAL_HTTP_MULTIPLEX="YES",
                GDAL_HTTP_VERSION="2", VSI_CACHE="TRUE")  # timeouts stop stalled reads hanging
WORKERS = 8
UNREADABLE = "requester-pays JPEG 2000 files"

def search_invalid(hazard):
    if hazard not in HAZARDS:
        return INVALID_CLOUD_ONLY
    cfg, defaults = HAZARDS[hazard]
    return defaults(cfg).invalid_classes

class StacCatalog:
    """Earth Search via pystac-client; items as dicts."""
    def __init__(self, url=STAC_URL):
        from pystac_client import Client
        self.client = Client.open(url)

    def search(self, bbox, start, end):
        s = self.client.search(collections=[COLLECTION], bbox=bbox, datetime=f"{start}/{end}", max_items=500)
        return [i.to_dict() for i in s.items()]

    def get(self, item_id):
        items = list(self.client.search(collections=[COLLECTION], ids=[item_id]).items())
        if not items:
            raise KeyError(f"{item_id} not found in {COLLECTION}")
        return items[0].to_dict()

# item helpers
def href(item, key):
    return item["assets"][key]["href"]

def item_date(item):
    return item["properties"]["datetime"][:10]

def baseline(item, default=None):
    return item["properties"].get("s2:processing_baseline", default)

def asset_offset(item, key):  # reflectance = DN * scale + offset, so DN offset = -offset / scale
    rb = item["assets"][key].get("raster:bands", [{}])[0]
    return int(round(-rb.get("offset", 0.0) / rb.get("scale", 1e-4)))

def l2a_offset(item, keys=tuple(ASSET.values())):
    """DN offset (0 or 1000) from asset metadata; the processing baseline is only cross-checked."""
    vals = {asset_offset(item, k) for k in keys}
    if len(vals) != 1:
        raise ValueError(f"{item['id']}: bands disagree on the L2A offset: {sorted(vals)}")
    off = vals.pop()
    if off not in (0, 1000):
        raise ValueError(f"{item['id']}: unexpected L2A offset {off}")
    if (pb := baseline(item)) is not None and off != (1000 if float(pb) >= 4.0 else 0):
        warnings.warn(f"{item['id']}: offset {off} but processing baseline {pb}")
    return off

def check_pair(t1, t2):
    g1, g2 = (t["properties"].get("grid:code") for t in (t1, t2))
    if g1 != g2:
        raise ValueError(f"dates are on different MGRS tiles: {g1} vs {g2}")
    if item_date(t1) >= item_date(t2):
        raise ValueError("t1 must be before t2")
    if baseline(t1) != baseline(t2):
        warnings.warn(f"processing baselines differ ({baseline(t1)} vs {baseline(t2)})")

def pinned_pair(scene, name, catalog):
    if not (scene.get("t1") and scene.get("t2")):
        raise SystemExit(f"{name}: no t1/t2 pinned. Run 'fetch_tiles.py pick {name} --write'")
    items = catalog.get(scene["t1"]), catalog.get(scene["t2"])
    check_pair(*items)
    return items

# geometry
class AoiOutsideScene(ValueError):
    pass

def grid_for(ds10, ds20, aoi, aoi_crs="EPSG:4326"):
    """(col0, row0, n_rows, n_cols) of whole tiles over the AOI on the 10 m raster, starting on a
    20 m pixel so SCL lines up."""
    t10, t20 = ds10.transform, ds20.transform
    if not (math.isclose(t10.a, RES) and math.isclose(t20.a, 2 * RES)):
        raise ValueError("unexpected pixel sizes")
    if not (math.isclose(t10.c, t20.c) and math.isclose(t10.f, t20.f)):
        raise ValueError("10 m and 20 m rasters don't share an origin")
    minx, miny, maxx, maxy = transform_bounds(aoi_crs, ds10.crs, *aoi, densify_pts=21)
    left, top = t10.c, t10.f
    over = {"west": left - minx, "east": maxx - left - ds10.width * RES,
            "south": top - ds10.height * RES - miny, "north": maxy - top}
    if sides := ", ".join(f"{k} by {v:.0f} m" for k, v in over.items() if v > 0):
        raise AoiOutsideScene(f"AOI extends past the scene edge ({sides}); try 'pick' or a smaller AOI")
    col0, row0 = (math.ceil(v / RES) for v in (minx - left, top - maxy))
    col0, row0 = col0 + col0 % 2, row0 + row0 % 2
    nc = (math.floor((maxx - left) / RES) - col0) // T
    nr = (math.floor((top - miny) / RES) - row0) // T
    if nr < 1 or nc < 1:
        raise ValueError(f"AOI is smaller than one {T} x {T} tile")
    return col0, row0, nr, nc

def aoi_of(scene):
    return (scene["aoi_lonlat"], "EPSG:4326") if "aoi_lonlat" in scene else (scene["aoi"], scene["aoi_crs"])

def open_pair(href10, href20):
    with rasterio.Env(**GDAL_ENV):
        return rasterio.open(href10), rasterio.open(href20)

def pair_grid(scene, items, key="nir"):
    """(grid, crs, transform) on the first item's raster, after checking all items share it."""
    grids = []
    for it in items:
        ds10, ds20 = open_pair(href(it, key), href(it, SCL_ASSET))
        with ds10, ds20:
            if not grids:
                grid, tr = grid_for(ds10, ds20, *aoi_of(scene)), ds10.transform
            grids.append((ds10.crs.to_string(), tuple(ds10.transform)[:6]))
    if len(set(grids)) > 1:
        raise ValueError("the two dates are on different grids")
    return grid, grids[0][0], tr

def window(item, key, grid, res=RES):  # download job for the grid on a res-metre asset
    c0, r0, nr, nc = grid
    k = res // RES
    return href(item, key), c0 // k, r0 // k, nc * T // k, nr * T // k

def read_block(url, col, row, w, h):
    with rasterio.Env(**GDAL_ENV), rasterio.open(url) as ds:
        return ds.read(1, window=Window(col, row, w, h), boundless=False)

def download(jobs, workers=WORKERS):
    """{(date, band): window job} -> {(date, band): array}, read in parallel."""
    t0, out = time.monotonic(), {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(read_block, *args): key for key, args in jobs.items()}
        for n, f in enumerate(as_completed(futs), 1):
            (d, band), a = futs[f], f.result()
            out[(d, band)] = a
            label = "SCL" if band == "scl" else f"B{band:02d}"
            print(f"  [{n}/{len(jobs)}] T{d + 1} {label} {a.shape[1]}x{a.shape[0]}, "
                  f"{time.monotonic() - t0:.0f} s", flush=True)
    return out

# search
def n_unreadable(rows):
    return sum(r.get("readable") is False for r in rows)

def assess(scene, catalog, max_cloud=80.0, local=True):
    """Items in the search window, by date, each with: share of hazard-valid SCL pixels in the AOI
    (None if unchecked), whether the AOI fits the scene, whether its files could be opened."""
    box, crs = aoi_of(scene)
    if crs != "EPSG:4326":
        box = transform_bounds(crs, "EPSG:4326", *box, densify_pts=21)
    items = sorted(catalog.search(list(box), scene["search"]["start"], scene["search"]["end"]),
                   key=lambda i: (i["properties"]["datetime"], i["id"]))
    inv, rows = search_invalid(scene["hazard"]), []
    for it in items:
        rows.append(row := {"item": it, "valid": None, "inside": None, "readable": None})
        if not (local and it["properties"].get("eo:cloud_cover", math.nan) <= max_cloud):
            continue
        try:
            grid, _, _ = pair_grid(scene, [it])
        except RasterioIOError:
            row["readable"] = False
            continue
        except AoiOutsideScene:
            row.update(readable=True, inside=False)
            continue
        scl = read_block(*window(it, SCL_ASSET, grid, 2 * RES))
        row.update(readable=True, inside=True, valid=float(rm.c3_mask_full(scl, S.VEGETATION, inv).mean()))
    return rows

def cmd_search(scene, name, catalog, max_cloud=80.0, local=True):
    rows = assess(scene, catalog, max_cloud, local)
    end = scene.get("event_end", scene["event_date"])
    print(f"{name}: {len(rows)} items, event {scene['event_date']}"
          + (f" to {end}" if end != scene["event_date"] else ""))
    print(f"{'id':28s} {'date':10s} {'base':6s} {'tile cloud':>10s} {'AOI valid':>9s}")
    marked = False
    for r in rows:
        it = r["item"]
        valid = ("not readable" if r["readable"] is False else "AOI not inside" if r["inside"] is False
                 else "-" if r["valid"] is None else f"{r['valid']:.1%}")
        mark = "  <- first image after the event" if not marked and item_date(it) > end else ""
        marked = marked or bool(mark)
        print(f"{it['id']:28s} {item_date(it):10s} {baseline(it, '?'):6s} "
              f"{it['properties'].get('eo:cloud_cover', math.nan):10.1f} {valid:>9s}{mark}")
    if n := n_unreadable(rows):
        print(f"{n} item(s) not readable ({UNREADABLE}, need AWS credentials); pick skips them")
    return rows

# pick
def choose_pair(rows, event_date, min_valid=0.9, event_end=None):
    """Best (t1, t2, gap, grid, baseline), or raise with the reason. Same tile and baseline, whole AOI
    inside, >= min_valid valid; t1 before event_date, t2 after event_end (default event_date).
    Per group: latest t1, earliest t2. Across groups: newest baseline, then shortest gap."""
    groups = {}
    for r in rows:
        if r["inside"] and r["valid"] is not None:
            groups.setdefault((r["item"]["properties"].get("grid:code"), baseline(r["item"], "")), []).append(r)
    if not groups:
        why = f" ({n} of {len(rows)} images could not be opened: {UNREADABLE})" if (n := n_unreadable(rows)) else ""
        raise ValueError(f"no readable image contains the whole AOI{why}. Widen the search window")
    best, misses = None, []
    for (grid, base), rs in groups.items():
        pre = [r for r in rs if item_date(r["item"]) < event_date]
        post = [r for r in rs if item_date(r["item"]) > (event_end or event_date)]
        good_pre, good_post = ([r for r in s if r["valid"] >= min_valid] for s in (pre, post))
        if not (good_pre and good_post):
            for side, cand in (("before", pre), ("after", post)):
                if cand:
                    c = max(cand, key=lambda r: r["valid"])
                    misses.append(f"{grid} baseline {base}: clearest {side} the event is {c['item']['id']} at {c['valid']:.1%}")
            continue
        t1 = max(good_pre, key=lambda r: item_date(r["item"]))
        t2 = min(good_post, key=lambda r: item_date(r["item"]))
        gap = (date.fromisoformat(item_date(t2["item"])) - date.fromisoformat(item_date(t1["item"]))).days
        if best is None or (float(base or 0), -gap) > best[0]:
            best = ((float(base or 0), -gap), t1, t2, gap, grid, base)
    if best is None:
        raise ValueError(f"no pair reaches {min_valid:.0%} valid AOI on both dates; " + "; ".join(misses)
                         + ". Widen the search window or lower --min-valid")
    return best[1:]

def cmd_pick(scene, name, catalog, scenes_path=None, min_valid=0.9, max_cloud=80.0):
    """Propose a pre/post pair; with scenes_path, pin it in scenes.json."""
    rows = assess(scene, catalog, max_cloud)
    win = f"{scene['search']['start']} to {scene['search']['end']}"
    try:
        t1, t2, gap, grid, base = choose_pair(rows, scene["event_date"], min_valid, scene.get("event_end"))
    except ValueError as e:
        raise SystemExit(f"{name}: {str(e).replace('; ', chr(10) + '  ')}\n(search window: {win})")
    i1, i2 = t1["item"], t2["item"]
    note = (f"Picked by 'fetch_tiles.py pick' (min valid {min_valid:.0%}): {grid}, baseline {base}, "
            f"{item_date(i1)} -> {item_date(i2)} ({gap} days), AOI valid {t1['valid']:.1%} and {t2['valid']:.1%}")
    print(f"{name}: t1 {i1['id']}  t2 {i2['id']}\n  {note}")
    if (scene.get("t1"), scene.get("t2")) not in ((None, None), (i1["id"], i2["id"])):
        print(f"  currently pinned: {scene.get('t1')}  {scene.get('t2')}")
    if scenes_path:
        scenes = json.loads(Path(scenes_path).read_text())
        scenes[name].update(t1=i1["id"], t2=i2["id"], choice_note=note)
        Path(scenes_path).write_text(json.dumps(scenes, indent=1, ensure_ascii=False) + "\n")
    return i1["id"], i2["id"]

# fetch
def cmd_fetch(scene, name, catalog, out_root):
    t1, t2 = pinned_pair(scene, name, catalog)
    offs = [l2a_offset(t1), l2a_offset(t2)]
    grid, crs, tr = pair_grid(scene, (t1, t2))
    c0, r0, nr, nc = grid
    print(f"{name}: {nr} x {nc} tiles, origin col {c0} row {r0} of {crs}, offsets {offs}")
    jobs = {}
    for d, it in enumerate((t1, t2)):
        jobs.update({(d, b): window(it, key, grid) for b, key in ASSET.items()})
        jobs[(d, "scl")] = window(it, SCL_ASSET, grid, 2 * RES)
    blocks = download(jobs)
    cut = lambda band, r, c, n=T: np.stack([blocks[(d, band)][r * n:(r + 1) * n, c * n:(c + 1) * n]
                                            for d in (0, 1)])
    (out := Path(out_root) / name).mkdir(parents=True, exist_ok=True)
    files = []
    for r in range(nr):
        for c in range(nc):
            col, row = c0 + c * T, r0 + r * T
            meta = {"event": name, "hazard": scene["hazard"], "tile_row": r, "tile_col": c,
                    "items": [t1["id"], t2["id"]], "dates": [item_date(t1), item_date(t2)],
                    "processing_baseline": [baseline(t1), baseline(t2)], "crs": crs,
                    "pixel_col": col, "pixel_row": row, "ul_xy": [tr.c + col * RES, tr.f - row * RES], "res_m": RES}
            files.append(f := out / f"{name}_r{r}_c{c}.npz")
            np.savez_compressed(f, **{f"B{b:02d}": cut(b, r, c).astype(np.uint16) for b in ASSET},
                                SCL=cut("scl", r, c, T // 2).astype(np.uint8),
                                l2a_offset=np.array(offs, np.int32), meta=np.array(json.dumps(meta)))
    summarise(name, scene["hazard"], files, out / "index.csv")
    return files

# first look
def crop_sha256(z):
    h = hashlib.sha256()
    for k in ("B03", "B04", "B08", "SCL", "l2a_offset"):
        h.update(np.ascontiguousarray(z[k]).tobytes())
    return h.hexdigest()

def summarise(name, hazard, files, index_path):
    """Reference model on every crop with the hazard's default registers -> index.csv."""
    cfg, rows = HAZARDS[hazard][0], []
    for f in sorted(files):
        z = np.load(f)
        dn, scl, regs = rm.crop_inputs(z, cfg, hazard)
        t = rm.run_pipeline(cfg, regs, dn, scl)["tile"]
        ok = [rm.c3_mask_full(rm.u_upsample_scl(s), S.VEGETATION, regs.invalid_classes).mean() for s in scl]
        meta = json.loads(str(z["meta"]))
        rows.append({"file": f.name, "row": meta["tile_row"], "col": meta["tile_col"],
                     "valid_t1": f"{ok[0]:.3f}", "valid_t2": f"{ok[1]:.3f}", "flag": rm.TileFlag(t.flag).name,
                     "change_count": t.change_count, "valid_count": t.valid_count,
                     "change_frac": f"{t.change_count / t.valid_count:.4f}" if t.valid_count else "",
                     "sha256": crop_sha256(z)})
    with open(index_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    flags = [r["flag"] for r in rows]
    print(f"{name}: {len(rows)} tiles: " + ", ".join(f"{k} {flags.count(k)}" for k in rm.TileFlag.__members__))
    return rows

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["search", "pick", "fetch", "summary"])
    ap.add_argument("events", nargs="*", help="events in scenes.json (default: all)")
    ap.add_argument("--scenes", default=str(HERE / "scenes.json"))
    ap.add_argument("--out", default=str(HERE / "crops"))
    ap.add_argument("--max-cloud", type=float, default=80.0, help="search: skip AOI check above this tile cloud %%")
    ap.add_argument("--no-local", action="store_true", help="search: skip the AOI check")
    ap.add_argument("--min-valid", type=float, default=0.9, help="pick: least valid share of the AOI per date")
    ap.add_argument("--write", action="store_true", help="pick: pin the pair in scenes.json")
    a = ap.parse_args(argv)
    scenes = json.loads(Path(a.scenes).read_text())
    events = a.events or list(scenes)
    if unknown := [e for e in events if e not in scenes]:
        ap.error(f"unknown event {unknown[0]}; known: {', '.join(scenes)}")
    if a.command in ("fetch", "summary"):
        for e in [e for e in events if scenes[e]["hazard"] not in HAZARDS]:
            print(f"{e}: skipped, no pipeline config for '{scenes[e]['hazard']}' yet (use scl_check.py)")
        events = [e for e in events if scenes[e]["hazard"] in HAZARDS]
    if a.command == "summary":
        for e in events:
            summarise(e, scenes[e]["hazard"], sorted((Path(a.out) / e).glob("*.npz")), Path(a.out) / e / "index.csv")
        return 0
    catalog = StacCatalog() if events else None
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