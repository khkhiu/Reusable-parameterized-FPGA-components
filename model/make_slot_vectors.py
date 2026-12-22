"""
Test vectors for H3's decision slot: what each rule and MLP must output, bit for bit.

    python make_slot_vectors.py        # needs h3_params.json; adds 8 real tiles if data/crops/cabuar is there

Writes vectors/CfgBurn16/<case>/ in make_vectors.py's format, plus for each set of constants below
    <set>_slot.u8       per pixel, the slot's output: bit 0 change (0 where invalid), bit 1 valid
    <set>_result.u32    P, flag, change_count, valid_count
and slot_sets.h, the same constants for C++. P is the set's tuned P on real tiles, else the case's own.

    r1, r3      the rule with fold 0's and fold 1's T: also the names of the variants that fix them
    m1, m2      the MLP with fold 0's and fold 1's weights: likewise
    rx1, rx2    T = 0 and the largest T, for r2 only
    mx1, mx2    weights that reach the lowest y and the lowest a, for m3 only
    mx3         m2 with its unused hidden unit switched on, for m3 only: every weight matters, so a
                wrongly loaded one shows
r2 runs every r set and m3 every m set, one tile after another, so stale T or weights show up.
"""

import argparse, json, zlib
from pathlib import Path
import numpy as np
import pandas as pd
import make_vectors as mv
import reference_model as rm
import slot_mlp as sm
import variant_d as vd

ROOT = Path(__file__).resolve().parent.parent
CROPS, PARAMS = ROOT / "data" / "crops" / "cabuar", ROOT / "model" / "h3_params.json"
NAME, TARGET = "CfgBurn16", mv.Target(rm.CfgBurn16, "burn")
F, OFF = TARGET.cfg.F_ND, 1000  # OFF: the L2A offset in the made-up tiles

def load_sets(path=PARAMS):
    """{set: (T, tuned P)}, {set: (w1, w2, tuned P)}, weight width. Tuned P is None for the extreme sets."""
    p = json.loads(Path(path).read_text())
    lim = 1 << (p["width"] - 1)
    rules = {n: (p["rule"][k]["T"], p["rule"][k]["P"]) for n, k in (("r1", 0), ("r3", 1))}
    mlps = {n: (np.array(m["w1"]), np.array(m["w2"]), m["P"]) for n, m in (("m1", p["mlp"][0]), ("m2", p["mlp"][1]))}
    rules |= {"rx1": (0, None), "rx2": (TARGET.cfg.T_MAX, None)}
    mlps |= {"mx1": (np.full((8, 5), lim - 1), np.full(9, -lim), None),
             "mx2": (np.full((8, 5), -lim), np.array([lim - 1] * 8 + [-lim]), None),
             "mx3": (mlps["m2"][0], np.where(mlps["m2"][1] == 0, 2, mlps["m2"][1]), None)}
    return rules, mlps, p["width"]

# Made-up tiles. Pixels are bands (after the offset) of shape (2, 2, n), [date][slot].
def rule_edges(T, rng, n):
    """Pixels where one DN decides: d2 is the last value that changes or the first that doesn't. A tenth sit
    exactly on the threshold."""
    a1, b1, s2 = rng.integers(0, 12000, 20 * n), rng.integers(1, 12000, 20 * n), rng.integers(2, 20000, 20 * n)
    s1, d1 = a1 + b1, a1 - b1
    d2 = ((d1 * s2 - ((T * s1 * s2) >> F)) // s1) + rng.integers(-1, 3, 20 * n)
    k = 256 * rng.integers(1, 60, n // 5)  # s1 = s2 = k: T * k is a whole number of 2^F for r1, r3 and T = 0
    d = 2 * rng.integers(-k // 2, k // 2 + 1)
    s1, d1, s2, d2 = (np.concatenate(v) for v in ((k, s1), (d, d1), (k, s2), (d - (T * k >> F), d2)))
    keep = np.flatnonzero((np.abs(d2) <= s2) & ((s2 + d2) % 2 == 0))[:n]
    return np.stack([[(s1 + d1) // 2, (s1 - d1) // 2], [(s2 + d2) // 2, (s2 - d2) // 2]])[:, :, keep]

def hidden(w1, x, width):
    return (x @ np.asarray(w1).T) >> (width - 1)

def mlp_edges(w1, w2, width, rng, n):
    """Pixels with y closest to 0, and with each hidden value next to its limits"""
    b = rng.integers(-300, 9000, (2, 2, 300000))
    x = sm.inputs(b)
    y, h = sm.output(w1, w2, width, x), hidden(w1, x, width)
    near = [np.flatnonzero(h[:, j] == v)[:20] for j in range(8) for v in (-1, 0, sm.H_MAX, sm.H_MAX + 1)]
    pick = [np.flatnonzero(y == v)[:n // 10] for v in (-1, 0, 1)] + [np.argsort(np.abs(y), kind="stable")[:n]] + near
    return b[:, :, np.concatenate(pick)]

def case_slot_edges(rules, mlps, width, rng, r):
    """Every rule's and MLP's decision boundary, every limit, and no-data, in random order"""
    v = np.array([-999, -1, 0, 7, 8, 8191, 8192, 64535])  # either side of each limit on x
    corners = np.stack(np.meshgrid(v, v, v, v)).reshape(2, 2, -1)
    parts = [corners] + [rule_edges(T, rng, 4000) for T, _ in rules.values()]
    parts += [mlp_edges(w1, w2, width, rng, 3000) for w1, w2, _ in mlps.values()]
    b = np.concatenate(parts, -1)
    b = np.concatenate([b, rng.integers(-300, 9000, (2, 2, rm.TILE_PIX - b.shape[-1]))], -1)
    dn = np.maximum(b[:, :, rng.permutation(rm.TILE_PIX)] + OFF, 1)
    dn[:, :, -4000:][rng.random((2, 2, 4000)) < 0.1] = 0
    return mv.Case(dn.reshape(2, 2, rm.TILE_H, rm.TILE_W), mv.clear_scl(), r)

def case_slot_random(rules, mlps, width, rng, r):
    """Random land-like values; every SCL code, on a fifth of the tile"""
    dn = rng.integers(1, 7000, (2, 2, rm.TILE_H, rm.TILE_W))
    scl = np.where(rng.random((2, rm.LR_H, rm.LR_W)) < 0.2, rng.integers(0, 16, (2, rm.LR_H, rm.LR_W)), 4)
    return mv.Case(dn, scl, r)

def case_slot_registers(rules, mlps, width, rng, r):
    """As slot_random, with every gain, offset and L2A offset different, so crossed registers show"""
    r.gain, r.offset = [[15000, 17500], [19000, 13500]], [[-400, 250], [600, -150]]
    r.l2a_offset, r.invalid_classes, r.P, r.V_min = [1000, 700], 0x20A, 9000, 30000
    return case_slot_random(rules, mlps, width, rng, r)

# Real tiles
def pick_real(folder=CROPS):
    """The most and least burned tile (of those that count as burned), and the first and last fire-free one,
    in each of folds 0 and 1: the ground that sets 1 and 2 were not fitted on"""
    t = pd.read_csv(folder / "index.csv")
    f = json.loads(PARAMS.read_text())["f"]
    out = []
    for k in (0, 1):
        burned = t[(t.fold == k) & (t.fire_free == 0) & (t.burned_frac >= f)].sort_values(["burned_frac", "file"])
        free = t[(t.fold == k) & (t.fire_free == 1)].sort_values("file")
        out += [folder / g.file.iloc[i] for g in (burned, free) for i in (0, -1)]
    return [p for p in out if p.exists()]

# Expected output
def decide(rules, mlps, width, band):
    """{set: change of each pixel}, before the valid bit"""
    out = {n: vd.loss(TARGET.cfg, "d1", band, T) for n, (T, _) in rules.items()}
    return out | {n: sm.output(w1, w2, width, sm.inputs(band)) > 0 for n, (w1, w2, _) in mlps.items()}

def expected(rules, mlps, width, out, regs, real):
    """The extra files of one case, from run_case's output"""
    files, valid = {}, out["chg_valid"]
    for n, change in decide(rules, mlps, width, out["band"]).items():
        P = (rules | mlps)[n][-1] if real else None
        P = regs.P if P is None else P
        tile = rm.c6_tile(change, valid, out["mask"], P, regs.V_min)
        files[f"{n}_slot.u8"] = (change & valid) + 2 * valid, "u1"
        files[f"{n}_result.u32"] = [P, tile.flag, tile.change_count, tile.valid_count], "<u4"
    return files

def header(rules, mlps, width):
    row = lambda v: "{" + ", ".join(map(str, np.asarray(v).tolist())) + "}"
    out = ["// slot_sets.h: generated by model/make_slot_vectors.py. Don't edit.",
           "#ifndef SLOT_SETS_H", "#define SLOT_SETS_H", "", f"static const int MLP_WIDTH = {width};", ""]
    out += [f"static const int {n}_T = {T};" for n, (T, _) in rules.items()] + [""]
    for n, (w1, w2, _) in mlps.items():
        out += [f"static const int {n}_w1[8][5] = {{{', '.join(row(r) for r in w1)}}};",
                f"static const int {n}_w2[9] = {row(w2)};"]
    return "\n".join(out + ["", "#endif", ""])

def generate(root, crops=(), params=PARAMS):
    root, sets, summary = Path(root), load_sets(params), []
    jobs = [(n, lambda rng, r, f=f: f(TARGET, rng, r), mv.first_line(f)) for n, (f, _, _) in mv.CASES.items()]
    jobs += [(f.__name__[5:], lambda rng, r, f=f: f(*sets, rng, r), mv.first_line(f))
             for f in (case_slot_edges, case_slot_random, case_slot_registers)]
    jobs += [(f"real_{p.stem}", lambda rng, r, p=p: mv.load_crop(p, TARGET), f"CaBuAr tile {p.name}") for p in crops]
    for name, build, text in jobs:
        rng = np.random.default_rng(zlib.crc32(f"{NAME}/{name}".encode()))
        case = build(rng, rm.burn_defaults(TARGET.cfg))
        out = mv.run_case(TARGET, case)
        mv.check_case(name, TARGET, case, out)
        extra = expected(*sets, out, case.regs, name.startswith("real_"))
        summary.append((NAME, name, mv.write_case(root, NAME, name, TARGET, case, out, text, extra)))
        print(f"{name[:40]:40s}", " ".join(f"{n}:{'-C?'[v[1]]}{v[2]:<6d}" for n, (v, _) in
                                          ((k[:-11], e) for k, e in extra.items() if k.endswith(".u32"))))
    (root / NAME / "slot_sets.h").write_text(header(*sets))
    mv.write_manifest(root, summary)
    return summary

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "vectors")
    a = ap.parse_args(argv)
    crops = pick_real() if (CROPS / "index.csv").exists() else []
    n = len(generate(a.out, crops))
    print(f"\n{n} vectors in {a.out / NAME}, {len(crops)} of them real. Per set: changed pixels, and the flag "
          "(C change, - no change, ? insufficient).")

if __name__ == "__main__":
    main()
