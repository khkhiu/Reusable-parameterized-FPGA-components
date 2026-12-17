"""
Fit C2's harmonisation coefficients on a landslide event's crops (from fetch_tiles.py).

Per band, the two dates are related by  band_t1 = a * band_t2 + b  over pixels that are valid on
both dates. Pixels that don't follow the line (real change, cloud edges) are dropped as outliers
and the line is refitted. The correction is then split evenly between the dates, so both are
mapped to a common level and neither date's half of C2 becomes an identity:
  t1: gain 1 / sqrt(a), offset -b / (2 sqrt(a))      t2: gain sqrt(a), offset b / (2 sqrt(a))
"""

from __future__ import annotations
import argparse, json, math, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "model"))
import reference_model as rm  # noqa: E402

JSON = HERE.parent / "model" / "fixed_regs.json"
KEEP = 2.5  # standard deviations
MIN_KEPT, MIN_CORR = 0.5, 0.5  # below these the two dates aren't comparable

def fit_line(x1, x2, rounds=20):
    """x1 = a * x2 + b by reduced major axis (noise on both dates), refitted without outliers.
    Returns (a, b, share of pixels kept)."""
    ok = np.ones(x1.shape, bool)
    for _ in range(rounds):
        a = x1[ok].std() / x2[ok].std()
        b = x1[ok].mean() - a * x2[ok].mean()
        res = x1 - (a * x2 + b)
        new = np.abs(res) <= KEEP * res[ok].std()
        if np.array_equal(new, ok):
            break
        ok = new
    if ok.mean() < MIN_KEPT or np.corrcoef(x1[ok], x2[ok])[0, 1] < MIN_CORR:
        raise ValueError(f"the dates don't follow one line: {ok.mean():.0%} of pixels kept")
    return a, b, ok.mean()

def split(a, b):
    """Raw (gain, offset) for t1 and t2."""
    r = math.sqrt(a)
    return [(round(g * (1 << rm.GAIN_FRAC)), round(o)) for g, o in ((1 / r, -b / (2 * r)), (r, b / (2 * r)))]

def valid_bands(files):
    """Offset-corrected bands (2 dates, 2 slots, pixels) over pixels valid on both dates."""
    out = []
    for f in files:
        dn, scl, regs = rm.crop_inputs(np.load(f), rm.CfgLandslide16, "landslide")
        b, nodata = rm.c1_band_sync(dn, regs.l2a_offset)
        ok = rm.c3_mask(scl[0], scl[1], regs.invalid_classes) & ~nodata.any(axis=0)
        out.append(b[:, :, ok])
    return np.concatenate(out, axis=2).astype(float)

def fit(files):
    """Returns (gain[date][slot], offset[date][slot], rows for the printed table)."""
    x = valid_bands(files)
    gain, offset, rows = [[0, 0], [0, 0]], [[0, 0], [0, 0]], []
    for s, band in enumerate(rm.ROUTE_LANDSLIDE):
        a, b, kept = fit_line(x[0, s], x[1, s])
        for d, (g, o) in enumerate(split(a, b)):
            gain[d][s], offset[d][s] = g, o
        after = [x[d, s] * gain[d][s] / (1 << rm.GAIN_FRAC) + offset[d][s] for d in (0, 1)]
        rows.append((f"B{band:02d}", a, b, kept, np.median(x[1, s] - x[0, s]), np.median(after[1] - after[0])))
    return gain, offset, rows

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("event", nargs="?", default="jolster_2019")
    ap.add_argument("--crops", default=str(HERE / "crops"))
    ap.add_argument("--write", action="store_true", help=f"save to {JSON.relative_to(HERE.parent)}")
    a = ap.parse_args(argv)
    files = sorted((Path(a.crops) / a.event).glob("*.npz"))
    if not files:
        raise SystemExit(f"No crops for {a.event}. Run: python fetch_tiles.py fetch {a.event}")
    gain, offset, rows = fit(files)
    print(f"{'band':5s} {'a':>7s} {'b':>8s} {'kept':>6s}   median t2 - t1, before -> after (DN)")
    for band, sl, ic, kept, before, after in rows:
        print(f"{band:5s} {sl:7.4f} {ic:8.1f} {kept:6.1%}   {before:8.1f} -> {after:.1f}")
    print(f"gain (raw Q2.14) {gain}\noffset (DN)      {offset}")
    if a.write:
        src = f"fit_harmonise.py on {len(files)} crops of {a.event}"
        JSON.write_text(f'{{\n "source": {json.dumps(src)},\n "gain": {gain},\n "offset": {offset}\n}}\n')
        print(f"Written to {JSON}. Next: cd ../model && python make_fixed_regs.py")

if __name__ == "__main__":
    main()
