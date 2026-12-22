"""
Cut CaBuAr (California burned areas, Sentinel-2 L2A at 20 m) into 256 x 256 tile pairs for H3.

    python cabuar_index.py inspect FILE...   # what a downloaded .hdf5 or .parquet file holds
    python cabuar_index.py cut FILE...       # scenes or patches -> tiles; those already done are skipped
    python cabuar_index.py group             # same ground -> same fold, writes index.csv

Rules and download commands: "CaBuAr" in README.md.
"""

from __future__ import annotations
import argparse, hashlib, json, re, sys, zlib
from pathlib import Path
import h5py, hdf5plugin  # noqa: F401  (hdf5plugin reads BZip2)
import numpy as np
import pandas as pd
import pyarrow as pa, pyarrow.compute as pc, pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "model"))
import reference_model as rm  # noqa: E402

OUT, RAW = HERE / "crops" / "cabuar", HERE / "raw" / "cabuar"
META, PATCHES = RAW / "metadata.parquet", RAW / "raw" / "patched" / "512x512.hdf5"
T, FOLDS = rm.TILE_W, 5
BANDS = "B01 B02 B03 B04 B05 B06 B07 B08 B8A B09 B11 B12".split()  # order in the files
READ = ["B02", "B04", "B08", "B12"]  # B02 and B04 for the offset and cloud tests, B08 and B12 to save
SKIP = {4: "mask wrong", 6: "cloud over the burned area", 8: "still burning", 12: "mask in no-data"}
BUFFER, OWN = 100, 5000  # px: distance to a fire (2 km); width not shared with the next Sentinel-2 tile
BRIGHT_DN, BRIGHT_MAX = 2000, 0.02  # cloud: B02 reflectance above 0.2 on more than 2% of a tile

PRODUCT = re.compile(r"_N(\d{4})_R\d{3}_T(\w{5})_")  # processing baseline and Sentinel-2 tile in a product name

def tree(g, depth=0):
    """Prints what a file holds: two entries at the top level, everything below them."""
    for name, x in list(g.items())[:2] if depth == 0 else g.items():
        size = f"{len(x)} entries" if isinstance(x, h5py.Group) else f"{x.dtype} {x.shape}, chunks {x.chunks}"
        print(f"  {'  ' * depth}{name}: {size} {dict(x.attrs)}")
        if isinstance(x, h5py.Group):
            tree(x, depth + 1)

def scenes(f):
    """(name, group) of every scene or patch: a group with post_fire and mask in it, at any depth.
    Full scenes are named by uuid; patches by uuid_n, the n-th patch of that scene with a burned pixel."""
    found = {}
    def look(name, g):
        if isinstance(g, h5py.Group) and {"post_fire", "mask"} <= set(g):
            assert name.split("/")[-1] not in found, f"{name}: in the file twice"
            found[name.split("/")[-1]] = g
    f.visititems(look)
    if not found:
        raise SystemExit(f"No scenes or patches in {f.filename}. Run inspect on it to see what it holds.")
    return list(found.items())

def is_patch(g):
    return max(g["mask"].shape) < 4 * T

def scene_of(name, g):
    return name.rsplit("_", 1)[0] if is_patch(g) else name

def products(path):
    """{(uid, is it the post-fire image): product name}. The metadata has one row per 512-pixel patch."""
    m = pd.read_parquet(path, columns=["uuid", "post", "name"]).drop_duplicates()
    m = m.drop_duplicates(["uuid", "post"], keep=False)
    return {(u, bool(p)): n for u, p, n in m.itertuples(index=False)}

def comments(g):
    """The authors' comment codes. The patch file has them on each patch; the full scenes have none."""
    c = g.attrs.get("comments", g["post_fire"].attrs.get("comments", ""))
    return [int(x) for x in re.findall(r"\d+", str(c))]

def patch_comments(path):
    """{scene: comment codes of all its patches}, so that the full scenes can use them too."""
    out = {}
    with h5py.File(path) as f:
        for name, g in scenes(f):
            out.setdefault(scene_of(name, g), set()).update(comments(g))
    return {k: sorted(v) for k, v in out.items()}

def read(ds, names):
    """Bands as (band, row, col), from (band, row, col) or (row, col, band), in blocks of whole chunks."""
    first = ds.shape[0] == len(BANDS)  # CaBuAr's full scenes store bands first
    assert first or ds.shape[2] == len(BANDS), f"{ds.name}: {ds.dtype} {ds.shape}"
    assert ds.dtype.kind in "ui", f"{ds.name}: {ds.dtype}"
    rows, idx = ds.shape[1 if first else 0], [BANDS.index(b) for b in names]
    chunk = (ds.chunks[1 if first else 0] if ds.chunks else T)
    step = chunk * -(-512 // chunk)
    out = np.empty((len(idx), rows, ds.shape[2 if first else 1]), np.uint16)
    for r in range(0, rows, step):
        out[:, r:r + step] = ds[idx, r:r + step] if first else np.moveaxis(ds[r:r + step][..., idx], -1, 0)
    return out

def darkest(im):
    """DN of the darkest 0.1% of B02 or B04. Without the L2A offset, it is near 0 unless haze covers the scene.
    With the offset it can be anywhere up to about 1000: values below 1000 are negative reflectances (shadow, water)."""
    return min(float(np.percentile(b[b > 0], 0.1)) if b.any() else np.nan for b in im[:2, ::4, ::4])

def per_tile(a):
    """Number of true pixels in each tile."""
    h, w = a.shape[-2] // T, a.shape[-1] // T
    return a[..., :h * T, :w * T].reshape(*a.shape[:-2], h, T, w, T).sum((-3, -1))

def choose(uid, im, burned, off, n_free):
    """im[date][band][row][col] -> one row per chosen tile, and why the others aren't fire-free."""
    valid = (im[:, 2:] > 0).all((0, 1))
    n_valid, n_burned = per_tile(valid), per_tile(burned & valid)
    bright = np.stack([per_tile(im[d, 0] > BRIGHT_DN + off[d]) for d in (0, 1)]) / T ** 2
    row, col = np.indices(n_valid.shape)
    span = lambda i: slice(max(i * T - BUFFER, 0), (i + 1) * T + BUFFER)
    near = np.array([[burned[span(r), span(c)].any() for c in col[0]] for r in row[:, 0]])
    far = ~near & ((np.maximum(row, col) + 1) * T <= OWN)
    full, dim = n_valid == T * T, bright.max(0) <= BRIGHT_MAX
    free = np.argwhere(far & full & dim)
    rng = np.random.default_rng(zlib.crc32(uid.encode()))  # the same choice every time
    free = free[np.sort(rng.permutation(len(free))[:n_free])]
    fire = np.argwhere((n_burned > 0) & (n_valid >= rm.TILE_PIX // 4))  # fewer valid: INSUFFICIENT in C6
    rows = [dict(file=f"{uid}_r{r}_c{c}.npz", uid=uid, row=r, col=c, fire_free=k,
                 burned_frac=round(n_burned[r, c] / n_valid[r, c], 6), valid_frac=round(n_valid[r, c] / T ** 2, 6),
                 bright_t1=round(bright[0, r, c], 6), bright_t2=round(bright[1, r, c], 6), offset_t1=off[0], offset_t2=off[1])
            for k, tiles in enumerate((fire, free)) for r, c in tiles.tolist()]
    return rows, dict(tiles_burned=len(fire), tiles_free=len(free), free_nodata=(far & ~full).sum(),
                      free_bright=(far & full & ~dim).sum())

def save_tile(path, t, im, burned):
    """Same keys as fetch_tiles.py. CaBuAr has no SCL, so it is vegetation everywhere, which C3 passes."""
    w = np.s_[..., t["row"] * T:(t["row"] + 1) * T, t["col"] * T:(t["col"] + 1) * T]
    a = {"B08": im[:, 2][w], "B12": im[:, 3][w], "mask": burned[w].astype(np.uint8)}
    t["sha256"] = hashlib.sha256(b"".join(x.tobytes() for x in a.values())).hexdigest()
    np.savez_compressed(path / t["file"], **a, SCL=np.full((2, rm.LR_H, rm.LR_W), 4, np.uint8),
                        l2a_offset=np.array([t["offset_t1"], t["offset_t2"]], np.int32),
                        meta=np.array(json.dumps({"hazard": "burn", "dataset": "CaBuAr", "resolution_m": 20})))

def cut_scene(uid, g, names, out, n_free, notes={}):
    """names: product of each date; notes: comments by scene. Returns (row for scenes.csv, rows for tiles.csv).
    A patch gives only burned tiles: its other tiles are next to the fire, and its place in the scene is unknown."""
    patch, scene, burned = is_patch(g), scene_of(uid, g), g["mask"][...].squeeze() > 0
    codes = comments(g) or notes.get(scene, [])
    cells = [] if patch or {4, 12} & set(codes) else np.argwhere(per_tile(burned)).tolist()  # 4, 12: mask unusable
    s = dict(uid=uid, scene=scene, source="patch" if patch else "full", comments="-".join(map(str, codes)),
             pre_product=names[0], post_product=names[1], burned_cells=" ".join(f"{r}_{c}" for r, c in cells))
    bad, found = [SKIP[c] for c in codes if c in SKIP], [PRODUCT.search(n) for n in names]
    if "pre_fire" not in g:
        return s | {"status": "no pre-fire image"}, []
    if bad or None in found or found[0][2] != found[1][2]:
        return s | {"status": bad[0] if bad else "dates not on one tile in the metadata"}, []
    im = np.stack([read(g[k], READ) for k in ("pre_fire", "post_fire")])
    off = [1000 if int(m[1]) >= 400 else 0 for m in found]  # baseline 04.00 added 1000 DN to every pixel
    dark = [darkest(d) for d in im]
    s |= dict(offset_t1=off[0], offset_t2=off[1], dark_t1=dark[0], dark_t2=dark[1])
    if any(o == 0 and d > 850 for o, d in zip(off, dark)):
        return s | {"status": "too bright for no L2A offset (haze over the scene?)"}, []
    tiles, counts = choose(uid, im, burned, off, 0 if patch else n_free)
    for t in tiles:
        save_tile(out, t, im, burned)
    return s | {"status": "used"} | counts, [t | {"scene": scene, "source": s["source"]} for t in tiles]

def load(path, dtype={"uid": str}):
    return pd.read_csv(path, dtype=dtype, keep_default_na=False) if path.exists() else pd.DataFrame()

def add(path, rows, key):
    """Adds rows to a CSV file, replacing any with the same key."""
    df = pd.concat([load(path, str), pd.DataFrame(rows)]).drop_duplicates(key, keep="last").sort_values(key)
    df.to_csv(path.with_suffix(".tmp"), index=False)
    path.with_suffix(".tmp").replace(path)

def cut(files, out, n_free, names, notes={}):
    out.mkdir(parents=True, exist_ok=True)
    for path in files:
        with h5py.File(path) as f:
            for uid, g in scenes(f):
                if uid in set(load(out / "scenes.csv").get("uid", [])):
                    continue
                key = scene_of(uid, g)
                s, tiles = cut_scene(uid, g, [names.get((key, post), "") for post in (False, True)], out, n_free, notes)
                if tiles:
                    add(out / "tiles.csv", tiles, "file")
                add(out / "scenes.csv", [s], "uid")  # last, so a scene listed here is complete
                print(f"{uid}  {s['status']}, {len(tiles)} tiles", flush=True)
    s = load(out / "scenes.csv")
    print(s.status.value_counts().to_string())
    print(s.filter(regex="^(tiles|free)_").apply(pd.to_numeric).sum().to_string())

def group(s, t):
    """Drops cloudy tiles, fire-free ones that burned in another scene, and the patches of any scene that was
    also cut whole (the full scene decides). Adds place and fold."""
    t = t[~((t.source == "patch") & t.scene.isin(s.scene[s.source == "full"]))]
    place = dict(zip(s.uid, s.post_product.str.extract(PRODUCT)[1]))  # same Sentinel-2 tile, same ground
    burned = {(place[u], c) for u, cells in zip(s.uid, s.burned_cells) for c in cells.split()}
    t = t.assign(place=t.uid.map(place))
    again = [k == 1 and (p, f"{r}_{c}") in burned for k, p, r, c in zip(t.fire_free, t.place, t.row, t.col)]
    t = t[~(np.array(again) | (t[["bright_t1", "bright_t2"]].max(axis=1) > BRIGHT_MAX))]
    n = t.assign(burned=1 - t.fire_free).groupby("place")[["burned", "fire_free"]].sum()
    load, fold = np.zeros((FOLDS, 2), int), {}
    for p, x in n.sort_values(["burned", "fire_free"], ascending=False, kind="stable").iterrows():
        fold[p] = min(range(FOLDS), key=lambda k: tuple(load[k]))  # largest place first, into the emptiest fold
        load[fold[p]] += x.to_numpy()
    return t.assign(fold=t.place.map(fold))

def inspect(path):
    if path.suffix == ".parquet":
        f = pq.ParquetFile(path)
        print(f"\n{path}: {f.metadata.num_rows} rows")
        first = next(f.iter_batches(1)).to_pylist()[0]
        for col in f.schema_arrow:
            n = "" if pa.types.is_nested(col.type) else f", {pc.count_distinct(f.read([col.name])[0])} different"
            print(f"  {col.name}: {str(col.type)[:80]}{n}, first {str(first[col.name])[:120]}", flush=True)
        return
    with h5py.File(path) as f:
        print(f"\n{path}: {len(f)} entries")
        tree(f)
        items = scenes(f)
        for kind in ("full scenes", "patches"):
            got = [(n, g) for n, g in items if is_patch(g) == (kind == "patches")]
            if got:
                print(f"{len(got)} {kind} of {len({scene_of(n, g) for n, g in got})} scenes, "
                      f"{sum('pre_fire' in g for _, g in got)} with pre_fire, {sum(bool(comments(g)) for _, g in got)} with comments")
        for uid, g in items[:3]:
            a, m = read(g["post_fire"], BANDS)[:, ::8, ::8], g["mask"][...]
            some = (a > 0).all(0)
            print(f"{uid}: comments {comments(g)}, mask values {np.unique(m)[:5]}, {(m > 0).mean():.2%} burned, "
                  f"{some.mean():.1%} of pixels have data. Medians:",
                  *(f"{b} {np.median(x[some]):.0f}" for b, x in zip(BANDS, a)), flush=True)

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["inspect", "cut", "group"])
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--free", type=int, default=10, help="cut: fire-free tiles to keep per scene (default 10)")
    ap.add_argument("--meta", type=Path, default=META, help="cut: metadata.parquet")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    if a.cmd == "inspect":
        for f in a.files:
            inspect(f)
    elif a.cmd == "cut":
        if not PATCHES.exists():
            print(f"WARNING: no {PATCHES}, so the full scenes' comments are unknown and none is left out for them")
        cut(a.files, a.out, a.free, products(a.meta), patch_comments(PATCHES) if PATCHES.exists() else {})
    else:
        s, tiles = load(a.out / "scenes.csv"), load(a.out / "tiles.csv")
        t = group(s, tiles)
        t.to_csv(a.out / "index.csv", index=False)
        print(f"{len(t)} of {len(tiles)} tiles kept")
        print(t.groupby(["fold", "fire_free"]).size().unstack(fill_value=0).rename(columns={0: "burned", 1: "fire-free"}))
        print("Burned tiles for each smallest burned fraction f:",
              *(f"f={f}: {(t.burned_frac >= f).sum()}" for f in (0.001, 0.01, 0.05, 0.1, 0.25, 0.5)))

if __name__ == "__main__":
    main()
