"""
Cut CaBuAr (California burned areas, Sentinel-2 L2A at 20 m) into 256 x 256 tile pairs for H3.

    python cabuar_index.py cut FILE...   # .hdf5 files -> tiles; scenes already done are skipped
    python cabuar_index.py group         # same ground -> same fold, writes index.csv

Rules and download commands: "CaBuAr" in README.md.
"""

import argparse, hashlib, json, re, sys, zlib
from pathlib import Path
import h5py, hdf5plugin  # noqa: F401  (hdf5plugin reads BZip2)
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "model"))
import reference_model as rm  # noqa: E402

OUT, RAW = HERE / "crops" / "cabuar", HERE / "raw" / "cabuar"
META, PATCHES = RAW / "metadata.parquet", RAW / "raw" / "patched" / "512x512.hdf5"
T, FOLDS, FREE = rm.TILE_W, 5, 10  # FREE: fire-free tiles to keep per scene
READ = [1, 3, 7, 11]  # B02, B04 (offset and cloud tests), B08, B12 (saved) among the files' 12 bands
SKIP = {4: "mask wrong", 6: "cloud over the burned area", 8: "still burning", 12: "mask in no-data"}
BUFFER, OWN = 100, 5000  # px: distance to a fire (2 km); width not shared with the next Sentinel-2 tile
BRIGHT_DN, BRIGHT_MAX = 2000, 0.02  # cloud: B02 reflectance above 0.2 on more than 2% of a tile
PRODUCT = re.compile(r"_N(\d{4})_R\d{3}_T(\w{5})_")  # processing baseline and Sentinel-2 tile in a product name

# Full scenes are named by uuid. Patches are named uuid_n, and their place in the scene is unknown.
def is_patch(g):
    return max(g["mask"].shape) < 4 * T

def scene_of(name, g):
    return name.rsplit("_", 1)[0] if is_patch(g) else name

def products():
    """{(scene, is it the post-fire image): product name}"""
    m = pd.read_parquet(META, columns=["uuid", "post", "name"]).drop_duplicates()
    return {(u, bool(p)): n for u, p, n in m.itertuples(index=False)}

def comments(g):
    return [int(c) for c in re.findall(r"\d+", str(g.attrs.get("comments", "")))]

def patch_comments():
    """{scene: comment codes of all its patches}. The full scenes have none of their own."""
    out = {}
    with h5py.File(PATCHES) as f:
        for name, g in f.items():
            out.setdefault(scene_of(name, g), set()).update(comments(g))
    return {k: sorted(v) for k, v in out.items()}

def read(ds):
    """The READ bands as (band, row, col). Full scenes store bands first, patches last."""
    return ds[READ] if ds.shape[0] == 12 else np.moveaxis(ds[...], -1, 0)[READ]

def darkest(im):
    """DN of the darkest 0.1% of B02 or B04: near 0 without the L2A offset, unless haze covers the scene."""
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
                 bright_t1=round(bright[0, r, c], 6), bright_t2=round(bright[1, r, c], 6),
                 offset_t1=off[0], offset_t2=off[1])
            for k, tiles in enumerate((fire, free)) for r, c in tiles.tolist()]
    return rows, dict(tiles_burned=len(fire), tiles_free=len(free), free_nodata=(far & ~full).sum(),
                      free_bright=(far & full & ~dim).sum())

def save_tile(out, t, im, burned):
    """Same keys as fetch_tiles.py. CaBuAr has no SCL, so it is vegetation everywhere, which C3 passes."""
    w = np.s_[..., t["row"] * T:(t["row"] + 1) * T, t["col"] * T:(t["col"] + 1) * T]
    a = {"B08": im[:, 2][w], "B12": im[:, 3][w], "mask": burned[w].astype(np.uint8)}
    t["sha256"] = hashlib.sha256(b"".join(x.tobytes() for x in a.values())).hexdigest()
    np.savez_compressed(out / t["file"], **a, SCL=np.full((2, rm.LR_H, rm.LR_W), 4, np.uint8),
                        l2a_offset=np.array([t["offset_t1"], t["offset_t2"]], np.int32),
                        meta=np.array(json.dumps({"hazard": "burn", "dataset": "CaBuAr", "resolution_m": 20})))

def cut_scene(uid, g, names, notes, out, n_free):
    """names: products by (scene, date); notes: comments by scene. Returns rows for scenes.csv and tiles.csv.
    A patch gives only burned tiles, because its other tiles are next to the fire."""
    patch, scene, burned = is_patch(g), scene_of(uid, g), g["mask"][...].squeeze() > 0
    pre, post = names.get((scene, False), ""), names.get((scene, True), "")
    codes = comments(g) or notes.get(scene, [])
    cells = [] if patch or {4, 12} & set(codes) else np.argwhere(per_tile(burned)).tolist()  # 4, 12: mask unusable
    s = dict(uid=uid, scene=scene, source="patch" if patch else "full", comments="-".join(map(str, codes)),
             pre_product=pre, post_product=post, burned_cells=" ".join(f"{r}_{c}" for r, c in cells))
    bad, found = [SKIP[c] for c in codes if c in SKIP], [PRODUCT.search(pre), PRODUCT.search(post)]
    if "pre_fire" not in g:
        return s | {"status": "no pre-fire image"}, []
    if bad:
        return s | {"status": bad[0]}, []
    if None in found or found[0][2] != found[1][2]:
        return s | {"status": "dates not on one tile in the metadata"}, []
    im = np.stack([read(g["pre_fire"]), read(g["post_fire"])])
    off = [1000 if int(m[1]) >= 400 else 0 for m in found]  # baseline 04.00 added 1000 DN to every pixel
    dark = [darkest(d) for d in im]
    s |= dict(offset_t1=off[0], offset_t2=off[1], dark_t1=dark[0], dark_t2=dark[1])
    if any(o == 0 and d > 850 for o, d in zip(off, dark)):
        return s | {"status": "too bright for no L2A offset (haze over the scene?)"}, []
    tiles, counts = choose(uid, im, burned, off, 0 if patch else n_free)
    for t in tiles:
        save_tile(out, t, im, burned)
        t |= {"scene": scene, "source": s["source"]}
    return s | {"status": "used"} | counts, tiles

def load(path, dtype={"uid": str}):
    return pd.read_csv(path, dtype=dtype, keep_default_na=False) if path.exists() else pd.DataFrame()

def add(path, rows, key):
    """Adds rows to a CSV file, replacing any with the same key."""
    pd.concat([load(path, str), pd.DataFrame(rows)]).drop_duplicates(key, keep="last").sort_values(key) \
        .to_csv(path, index=False)

def cut(files, out=OUT, n_free=FREE):
    out.mkdir(parents=True, exist_ok=True)
    names, notes = products(), patch_comments()
    for path in files:
        with h5py.File(path) as f:
            for uid in sorted(set(f) - set(load(out / "scenes.csv").get("uid", []))):
                s, tiles = cut_scene(uid, f[uid], names, notes, out, n_free)
                if tiles:
                    add(out / "tiles.csv", tiles, "file")
                add(out / "scenes.csv", [s], "uid")  # last, so a scene listed here is complete
                print(f"{uid}  {s['status']}, {len(tiles)} tiles", flush=True)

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
    size, fold = np.zeros((FOLDS, 2), int), {}
    for p, x in n.sort_values(["burned", "fire_free"], ascending=False, kind="stable").iterrows():
        fold[p] = min(range(FOLDS), key=lambda k: tuple(size[k]))  # largest place first, into the emptiest fold
        size[fold[p]] += x.to_numpy()
    return t.assign(fold=t.place.map(fold))

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["cut", "group"])
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    if a.cmd == "cut":
        return cut(a.files, a.out)
    t = group(load(a.out / "scenes.csv"), load(a.out / "tiles.csv"))
    t.to_csv(a.out / "index.csv", index=False)
    print(t.groupby(["fold", "fire_free"]).size().unstack(fill_value=0).rename(columns={0: "burned", 1: "fire-free"}))

if __name__ == "__main__":
    main()
