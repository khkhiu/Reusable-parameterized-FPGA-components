"""
Which SCL classes does burned ground get? Decides the burn config's C3 class set.

Finds burned pixels by dNBR between the pinned dates and tabulates their SCL classes against
unburned ones. If burned ground reads as cloud shadow or dark area, the base invalid set would
mask exactly the pixels a burn alert needs.

python scl_check.py carr_2018 [--burned 0.44]
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
import numpy as np
import fetch_tiles as ft
from fetch_tiles import rm

NIR, SWIR2 = "nir", "swir22"  # B08 (10 m), B12 (20 m)
BURNED_DNBR, UNBURNED_DNBR = 0.27, 0.10  # Key and Benson (2006)
C = rm.SclClass
CLOUD = (C.CLOUD_MED, C.CLOUD_HIGH, C.CIRRUS)

def nbr(nir_dn, swir_dn, off_nir, off_swir):
    """NBR, NaN where a band is no-data (DN 0) or the sum isn't positive."""
    n, s = nir_dn.astype(float) - off_nir, swir_dn.astype(float) - off_swir
    ok = (nir_dn > 0) & (swir_dn > 0) & (n + s > 0)
    out = np.full(n.shape, np.nan)
    out[ok] = (n[ok] - s[ok]) / (n[ok] + s[ok])
    return out

def mean_2x2(a):
    """10 m -> 20 m block mean; blocks with any no-data (0) become 0."""
    h, w = a.shape[0] // 2 * 2, a.shape[1] // 2 * 2
    b = a[:h, :w].astype(float).reshape(h // 2, 2, w // 2, 2)
    return np.where((b == 0).any(axis=(1, 3)), 0, b.mean(axis=(1, 3)))

def breakdown(scl, dnbr, burned=BURNED_DNBR, unburned=UNBURNED_DNBR):
    """Pixel counts and per-class shares (index = SCL code) of burned and unburned pixels."""
    ok = ~np.isnan(dnbr)
    d = np.where(ok, dnbr, 0.0)
    b, u = ok & (d >= burned), ok & (d < unburned)
    share = lambda m, s: np.bincount(s[m].astype(int), minlength=12)[:12] / m.sum() if m.any() else np.zeros(12)
    return {"n_valid": int(ok.sum()), "n_burned": int(b.sum()), "n_unburned": int(u.sum()),
            "burned_t2": share(b, scl[1]), "burned_t1": share(b, scl[0]), "unburned_t2": share(u, scl[1])}

def report(res, burned=BURNED_DNBR, unburned=UNBURNED_DNBR):
    """Print and return the class table and what it means for the burn class set."""
    base, bt2 = [c for c in C if rm.INVALID_BASE >> c & 1], res["burned_t2"]
    lines = [f"dNBR computable: {res['n_valid']} px; burned (>= {burned}): {res['n_burned']}; "
             f"unburned (< {unburned}): {res['n_unburned']}", "",
             f"{'SCL class':22s} {'burned @t2':>11s} {'burned @t1':>11s} {'unburned @t2':>13s}"]
    lines += [f"{c.value:2d} {c.name:17s}{' *' if c in base else '  '} {bt2[c]:10.1%} "
              f"{res['burned_t1'][c]:11.1%} {res['unburned_t2'][c]:13.1%}" for c in C]
    lines += ["", "* in the base invalid set",
              f"Burned pixels the base set would mask on t2: {sum(bt2[c] for c in base):.1%}"]
    if res["n_burned"] == 0:
        lines.append("No burned pixels: check the dates bracket the fire and the AOI covers it.")
    else:
        notes = [msg.format(v) for v, msg in [
            (bt2[C.CLOUD_SHADOW], "{:.0%} of burned pixels are labelled cloud shadow, which the base set "
                                  "masks: consider dropping cloud shadow from the burn set."),
            (bt2[C.DARK], "{:.0%} are labelled dark area: keep it valid for burn (the default does)."),
            (bt2[C.WATER], "{:.0%} are labelled water: keep it valid for burn."),
            (sum(bt2[c] for c in CLOUD), "{:.0%} of 'burned' pixels are cloud on t2, probably cloud, not burn: "
                                         "pick a clearer t2.")] if v >= 0.05]
        lines += notes or ["Burned pixels get ordinary land classes: the base set works for burn."]
    print(text := "\n".join(lines))
    return text

def read_event(scene, name, catalog):
    """Download the AOI on both dates -> (scl (2, H, W), dnbr (H, W), info)."""
    items = ft.pinned_pair(scene, name, catalog)
    offs = [ft.l2a_offset(it, (NIR, SWIR2)) for it in items]
    grid, _, _ = ft.pair_grid(scene, items, NIR)
    jobs = {}
    for d, it in enumerate(items):
        jobs[(d, 8)] = ft.window(it, NIR, grid)
        jobs[(d, 12)] = ft.window(it, SWIR2, grid, 2 * ft.RES)
        jobs[(d, "scl")] = ft.window(it, ft.SCL_ASSET, grid, 2 * ft.RES)
    blk = ft.download(jobs)
    n = [nbr(mean_2x2(blk[(d, 8)]), blk[(d, 12)], offs[d], offs[d]) for d in (0, 1)]
    info = {"items": [i["id"] for i in items], "dates": [ft.item_date(i) for i in items],
            "offsets": offs, "size_20m": [grid[2] * ft.T // 2, grid[3] * ft.T // 2]}
    return np.stack([blk[(d, "scl")] for d in (0, 1)]), n[0] - n[1], info

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("event", help="burn event in scenes.json with t1/t2 pinned")
    ap.add_argument("--scenes", default=str(ft.HERE / "scenes.json"))
    ap.add_argument("--out", default=str(ft.HERE / "crops"))
    ap.add_argument("--burned", type=float, default=BURNED_DNBR, help="dNBR >= this is burned")
    ap.add_argument("--unburned", type=float, default=UNBURNED_DNBR, help="dNBR < this is unburned")
    a = ap.parse_args(argv)
    scenes = json.loads(Path(a.scenes).read_text())
    if a.event not in scenes:
        ap.error(f"unknown event {a.event}; known: {', '.join(scenes)}")
    scl, dnbr, info = read_event(scenes[a.event], a.event, ft.StacCatalog())
    print(f"{a.event}: {' -> '.join(info['dates'])}, offsets {info['offsets']}\n")
    text = report(breakdown(scl, dnbr, a.burned, a.unburned), a.burned, a.unburned)
    (out := Path(a.out) / a.event).mkdir(parents=True, exist_ok=True)
    (out / "scl_check.txt").write_text(json.dumps(info) + "\n\n" + text + "\n")
    return 0

if __name__ == "__main__":
    sys.exit(main())
