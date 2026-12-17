"""
What variant D must output, and how far that is from the spec. Run after make_vectors.py and
make_fixed_regs.py.

D decides change without dividing (hls/top/top_d.h):
    s1 * (d2 + T * s2) < d1 * s2,  with s = A + B > 0 and d = A - B limited to [-s, s]
D1 works this out exactly. D2 also drops the low bits of d2 + T * s2. Neither rounds ND, so both
can differ from the spec on pixels very close to the threshold.

Writes d1_result.u32 and d2_result.u32 into every CfgLandslide16 vector, for top_const_tb.cpp,
and results/variant_d_vs_spec.csv. Exits with an error if D is outside the tolerance:
no tile's flag differs, and at most 1 in 10,000 valid pixels does, over all vectors together.
"""

from __future__ import annotations
import argparse, csv, json, sys
from pathlib import Path
import numpy as np
import reference_model as rm
from make_vectors import CONFIGS

CONFIG = "CfgLandslide16"
STEPS = ("d1", "d2")
U_FRAC = 9  # D2: fractional bits kept in d2 + T * s2 (UF in top_d.h)
MAX_PIXELS = 1e-4
ROOT = Path(__file__).resolve().parent.parent

def loss(cfg, step, band, T):
    """Per-pixel change from C2's output band[date][slot]. Only meaningful where A + B > 0."""
    a, b = band[:, rm.SLOT_A], band[:, rm.SLOT_B]
    if step == "d1":
        s = a + b
        d = np.clip(a - b, -np.abs(s), np.abs(s))
    else:  # a negative band set to 0 gives the same d / s as the limit does
        a, b = np.maximum(a, 0), np.maximum(b, 0)
        s, d = a + b, a - b
    F = cfg.F_ND
    u = (d[rm.T2] << F) + int(T) * s[rm.T2]
    if step == "d2":
        drop = F - U_FRAC
        u, F = u >> drop, U_FRAC
    return s[rm.T1] * u < ((d[rm.T1] * s[rm.T2]) << F)

def read_case(d):
    raw = json.loads((d / "meta.json").read_text())["regs_raw"]
    get = lambda f, t, n: np.fromfile(d / f, t).reshape(n, n)
    dn = np.array([[get(f"dn_{s}_{t}.u16", "<u2", rm.TILE_W) for s in "ab"] for t in ("t1", "t2")])
    return rm.Regs(**raw), dn, np.array([get(f"scl_{t}.u8", "u1", rm.TILE_W // 2) for t in ("t1", "t2")])

def compare(cfg, regs, dn, scl):
    """Returns the spec's tile result, and per step (tile result, number of valid pixels that differ)."""
    o = rm.run_pipeline(cfg, regs, dn, scl)
    valid = o["chg_valid"] & o["mask"]
    out = {}
    for step in STEPS:
        chg = loss(cfg, step, o["band"], regs.T)
        tile = rm.c6_tile(chg, o["chg_valid"], o["mask"], regs.P, regs.V_min)
        out[step] = tile, int(((chg != o["change"]) & valid).sum())
    return o["tile"], out

def within_tolerance(rows):
    """rows: [(spec tile, {step: (tile, pixels)})] -> {step: (flags that differ, pixels, share, ok)}"""
    total = sum(spec.valid_count for spec, _ in rows)
    res = {}
    for step in STEPS:
        flags = sum(out[step][0].flag != spec.flag for spec, out in rows)
        px = sum(out[step][1] for _, out in rows)
        res[step] = flags, px, px / max(total, 1), flags == 0 and px <= MAX_PIXELS * total
    return res

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vectors", default=str(ROOT / "vectors"))
    ap.add_argument("--csv", default=str(ROOT / "results" / "variant_d_vs_spec.csv"))
    a = ap.parse_args(argv)
    cfg = CONFIGS[CONFIG].cfg
    dirs = sorted(p.parent for p in (Path(a.vectors) / CONFIG).glob("*/meta.json"))
    if not dirs:
        sys.exit(f"No vectors in {a.vectors}/{CONFIG}. Run make_vectors.py and make_fixed_regs.py first.")

    rows = []
    table = [["case", "valid_px", "change_spec", "change_d1", "change_d2",
              "differ_d1", "differ_d2", "flag_spec", "flag_d1", "flag_d2"]]
    for d in dirs:
        spec, out = compare(cfg, *read_case(d))
        rows.append((spec, out))
        tiles = [out[s][0] for s in STEPS]
        for step, t in zip(STEPS, tiles):
            np.array([t.flag, t.change_count, t.valid_count], "<u4").tofile(d / f"{step}_result.u32")
        table.append([d.name, spec.valid_count, spec.change_count, *(t.change_count for t in tiles),
                      *(out[s][1] for s in STEPS), spec.flag, *(t.flag for t in tiles)])
    Path(a.csv).parent.mkdir(parents=True, exist_ok=True)
    with open(a.csv, "w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(table)

    print(f"{'case':25s} {'valid px':>9} {'D1 differs':>11} {'D2 differs':>11}")
    for r in table[1:]:
        print(f"{r[0]:25s} {r[1]:9d} {r[5]:11d} {r[6]:11d}")
    print()
    ok = True
    for step, (flags, px, share, good) in within_tolerance(rows).items():
        ok &= good
        print(f"{step.upper()} {'within' if good else 'OUTSIDE'} tolerance: {flags} of {len(rows)} flags differ, "
              f"{px} valid pixels differ ({share * 1e6:.1f} per million, limit {MAX_PIXELS * 1e6:.0f})")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
