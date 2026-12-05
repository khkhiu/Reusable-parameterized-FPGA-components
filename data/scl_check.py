"""
scl_check.py: which SCL classes does burned ground get? Decides the burn config's C3 class set.

For a pinned burn event in scenes.json, reads B08 (10 m, averaged to 20 m), B12 and SCL (20 m)
over the AOI on both dates, finds burned pixels by dNBR = NBR_t1 - NBR_t2, and tabulates their
SCL classes against unburned pixels. If many burned pixels fall in cloud shadow or dark area,
the base invalid set would mask exactly the pixels a burn alert needs.

    python scl_check.py carr_2018
    python scl_check.py carr_2018 --burned 0.44      # stricter burned threshold
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

import fetch_tiles as ft
from fetch_tiles import rm  # reference_model, already on the path

NIR, SWIR2 = "nir", "swir22"  # Earth Search asset keys for B08 and B12
# Key and Benson (2006) dNBR classes: unburned -0.1..0.1, low 0.1..0.27, moderate-low and above >= 0.27.
BURNED_DNBR, UNBURNED_DNBR = 0.27, 0.10
CLOUD = (rm.SclClass.CLOUD_MED, rm.SclClass.CLOUD_HIGH, rm.SclClass.CIRRUS)


def asset_offset(item, key):
    """DN offset (0 or 1000) of one asset, from its own raster metadata (as ft.l2a_offset)."""
    rb = item["assets"][key].get("raster:bands", [{}])[0]
    return int(round(-rb.get("offset", 0.0) / rb.get("scale", 1e-4)))


def nbr(nir_dn, swir_dn, off_nir, off_swir):
    """NBR in float, NaN where either band is no-data (DN 0) or the sum is not positive."""
    n = nir_dn.astype(np.float64) - off_nir
    s = swir_dn.astype(np.float64) - off_swir
    ok = (nir_dn > 0) & (swir_dn > 0) & (n + s > 0)
    out = np.full(n.shape, np.nan)
    out[ok] = (n[ok] - s[ok]) / (n[ok] + s[ok])
    return out


def mean_2x2(a):
    """10 m -> 20 m by averaging each 2x2 block; a block with any no-data (0) becomes 0."""
    h, w = a.shape[0] // 2 * 2, a.shape[1] // 2 * 2
    b = a[:h, :w].astype(np.float64).reshape(h // 2, 2, w // 2, 2)
    out = b.mean(axis=(1, 3))
    out[(b == 0).any(axis=(1, 3))] = 0
    return out


def breakdown(scl, dnbr, burned=BURNED_DNBR, unburned=UNBURNED_DNBR):
    """Share of burned and unburned pixels in each SCL class.

    scl: (2, H, W) class codes for t1 and t2; dnbr: (H, W), NaN where not computable.
    Returns a dict with pixel counts and per-class shares (index = class code).
    """
    ok = ~np.isnan(dnbr)
    d = np.where(ok, dnbr, 0.0)
    b, u = ok & (d >= burned), ok & (d < unburned)

    def share(mask, s):
        n = int(mask.sum())
        return np.bincount(s[mask].astype(np.int64), minlength=12)[:12] / n if n else np.zeros(12)

    return {"n_valid": int(ok.sum()), "n_burned": int(b.sum()), "n_unburned": int(u.sum()),
            "burned_t2": share(b, scl[1]), "burned_t1": share(b, scl[0]),
            "unburned_t2": share(u, scl[1])}


def report(res, burned=BURNED_DNBR, unburned=UNBURNED_DNBR):
    """Print the table and what it means for the burn class set. Returns the text."""
    lines = [f"dNBR computable: {res['n_valid']} px; burned (dNBR >= {burned}): {res['n_burned']}; "
             f"unburned (dNBR < {unburned}): {res['n_unburned']}",
             "",
             f"{'SCL class':22s} {'burned @t2':>11s} {'burned @t1':>11s} {'unburned @t2':>13s}"]
    base = rm.INVALID_BASE
    for c in rm.SclClass:
        mark = " *" if base >> c & 1 else "  "
        lines.append(f"{c.value:2d} {c.name:17s}{mark} {res['burned_t2'][c]:10.1%} "
                     f"{res['burned_t1'][c]:11.1%} {res['unburned_t2'][c]:13.1%}")
    masked = sum(res["burned_t2"][c] for c in rm.SclClass if base >> c & 1)
    lines += ["", "* in the base invalid set (no-data, saturated, cloud shadow, medium/high cloud, cirrus)",
              f"Burned pixels the base set would mask on t2: {masked:.1%}"]
    if res["n_burned"] == 0:
        lines.append("No burned pixels found: check the dates bracket the fire and the AOI covers it.")
    else:
        notes = []
        shadow, dark = res["burned_t2"][rm.SclClass.CLOUD_SHADOW], res["burned_t2"][rm.SclClass.DARK]
        water = res["burned_t2"][rm.SclClass.WATER]
        cloud = sum(res["burned_t2"][c] for c in CLOUD)
        if shadow >= 0.05:
            notes.append(f"{shadow:.0%} of burned pixels are labelled cloud shadow; the base set masks "
                         "them. Consider dropping cloud shadow from the burn set (and accept real "
                         "shadow false alarms), or relying on medium/high cloud only.")
        if dark >= 0.05:
            notes.append(f"{dark:.0%} are labelled dark area; keep dark area valid for burn "
                         "(it is not in the base set, so the default already does).")
        if water >= 0.05:
            notes.append(f"{water:.0%} are labelled water; keep water valid for burn.")
        if cloud >= 0.05:
            notes.append(f"{cloud:.0%} of 'burned' pixels are cloud on t2. Cloud also lowers NBR, so "
                         "these are probably cloud, not burn: pick a clearer t2.")
        lines += notes or ["Burned pixels mostly get ordinary land classes: the base set works for burn."]
    text = "\n".join(lines)
    print(text)
    return text


def read_event(scene, name, catalog):
    """Download the AOI on both dates. Returns (scl (2,H,W), dnbr (H,W), info dict)."""
    if not (scene.get("t1") and scene.get("t2")):
        raise SystemExit(f"{name}: no t1/t2 pinned. Run 'fetch_tiles.py pick {name} --write' first")
    items = [catalog.get(scene["t1"]), catalog.get(scene["t2"])]
    ft.check_pair(*items)
    offs = []
    for it in items:
        o = {k: asset_offset(it, k) for k in (NIR, SWIR2)}
        if len(set(o.values())) != 1:
            raise ValueError(f"{it['id']}: B08 and B12 disagree on the L2A offset: {o}")
        offs.append(o[NIR])
    ds10, ds20 = ft.open_pair(items[0]["assets"][NIR]["href"], items[0]["assets"][ft.SCL_ASSET]["href"])
    with ds10, ds20:
        c0, r0, nr, nc = ft.grid_for(ds10, ds20, *ft.aoi_of(scene))
        crs, tr = ds10.crs.to_string(), tuple(ds10.transform)[:6]
    o10, o20 = ft.open_pair(items[1]["assets"][NIR]["href"], items[1]["assets"][ft.SCL_ASSET]["href"])
    with o10, o20:
        if o10.crs.to_string() != crs or tuple(o10.transform)[:6] != tr:
            raise ValueError("the two dates are on different grids")
    W, H = nc * ft.T, nr * ft.T
    jobs = {}
    for d, it in enumerate(items):
        jobs[(d, 8)] = (it["assets"][NIR]["href"], c0, r0, W, H)
        jobs[(d, 12)] = (it["assets"][SWIR2]["href"], c0 // 2, r0 // 2, W // 2, H // 2)
        jobs[(d, "scl")] = (it["assets"][ft.SCL_ASSET]["href"], c0 // 2, r0 // 2, W // 2, H // 2)
    blk = ft.download(jobs)
    n = [nbr(mean_2x2(blk[(d, 8)]), blk[(d, 12)], offs[d], offs[d]) for d in (0, 1)]
    scl = np.stack([blk[(d, "scl")] for d in (0, 1)])
    info = {"items": [i["id"] for i in items], "dates": [ft.item_date(i) for i in items],
            "offsets": offs, "size_20m": [H // 2, W // 2]}
    return scl, n[0] - n[1], info


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("event", help="burn event name in scenes.json, with t1/t2 pinned")
    ap.add_argument("--scenes", default=str(ft.HERE / "scenes.json"))
    ap.add_argument("--out", default=str(ft.HERE / "crops"))
    ap.add_argument("--burned", type=float, default=BURNED_DNBR, help="dNBR at or above this is burned")
    ap.add_argument("--unburned", type=float, default=UNBURNED_DNBR, help="dNBR below this is unburned")
    a = ap.parse_args(argv)
    scenes = json.loads(Path(a.scenes).read_text())
    if a.event not in scenes:
        ap.error(f"unknown event {a.event}; known: {', '.join(scenes)}")
    scl, dnbr, info = read_event(scenes[a.event], a.event, ft.StacCatalog())
    print(f"{a.event}: {info['dates'][0]} -> {info['dates'][1]}, {info['size_20m'][0]} x "
          f"{info['size_20m'][1]} px at 20 m, offsets {info['offsets']}\n")
    res = breakdown(scl, dnbr, a.burned, a.unburned)
    text = report(res, a.burned, a.unburned)
    out = Path(a.out) / a.event
    out.mkdir(parents=True, exist_ok=True)
    (out / "scl_check.txt").write_text(json.dumps(info) + "\n\n" + text + "\n")
    print(f"\nwritten to {out / 'scl_check.txt'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
