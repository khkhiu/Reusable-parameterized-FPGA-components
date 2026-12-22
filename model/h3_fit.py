"""
H3 on real tiles: tune the rule, train the MLP, and compare them on ground neither has seen.

    python h3_fit.py        # needs data/crops/cabuar, takes some minutes

For each of the five folds, everything is fitted on the other four and scored on that one. Both deciders
get the same two tile-level settings, chosen the same way: a pixel threshold (T for the rule, the output
bias w2[8] for the MLP) and P. The choice maximises balanced accuracy, (detection + 1 - false alarms) / 2,
which does not depend on how many fire-free tiles there are.

Writes results/h3_accuracy.csv (scores) and model/h3_params.json (T, P and integer weights per fold).
"""

import json
from pathlib import Path
import numpy as np
import pandas as pd
import reference_model as rm
import slot_mlp as sm

ROOT = Path(__file__).resolve().parent.parent
CROPS = ROOT / "data" / "crops" / "cabuar"
CFG = rm.CfgBurn16
F_MAIN, F_ALL = 0.05, (0.01, 0.05, 0.1)  # burned fraction from which a tile counts as burned
WIDTHS = (4, 6, 8, 10)  # bits per weight; None below is floating point
LOSS_OK = 0.01  # freeze the smallest width within this of floating point, on the training folds
T_STEP, T_N = 128, 128  # T = 0, 1/128, ... in raw units of 2^-14
P_RAW = np.unique(np.geomspace(2, 65535 * 0.5, 60).astype(int))
PER_TILE, STARTS, STEPS, BATCH = 1000, 4, 4000, 4096  # pixels per class and tile; training runs, steps and batch

# Tiles
def load_tiles(folder=CROPS):
    """index.csv, and per tile and pixel: MLP inputs, the rule's score, valid, burned"""
    t = pd.read_csv(folder / "index.csv")
    x = np.empty((len(t), rm.TILE_PIX, sm.N_IN + 1), np.float32)
    rule, valid, burned = np.empty(x.shape[:2], np.int16), np.empty(x.shape[:2], bool), np.empty(x.shape[:2], bool)
    for i, f in enumerate(t.file):
        with np.load(folder / f) as z:
            dn, _, regs = rm.crop_inputs(z, CFG, "burn")
            burned[i] = z["mask"].ravel() > 0
        b, nodata = rm.c1_band_sync(dn.reshape(2, 2, -1), regs.l2a_offset)
        valid[i] = ~nodata.any(0) & (b.sum(1) > 0).all(0)
        x[i], rule[i] = sm.inputs(b), rule_score(b, valid[i])
    return t, x, rule, valid, burned

def rule_score(b, valid):
    """Largest k for which the exact rule (variant_d, step d1) calls the pixel changed at T = k * T_STEP; -1 if none"""
    s = np.where(valid, b.sum(1), 1)
    d = np.clip(b[:, 0] - b[:, 1], -s, s)
    top = ((d[0] * s[1] - d[1] * s[0]) << CFG.F_ND) - 1
    return np.clip(top // (s[0] * s[1]) // T_STEP, -1, T_N - 1)

# MLP
def net(w1, w2, x, width):
    """Hidden values and output in units of 256. width None: floating point; else exactly slot_mlp, over 2^(width - 1)."""
    h = np.maximum(x @ w1.T, 0)
    if width:
        h = np.minimum(np.floor(h), sm.H_MAX)
    return h, h @ w2[:-1] + w2[-1] * sm.BIAS

def rounded(w, width):
    lim = 1 << (width - 1) if width else 1
    return np.clip(np.round(w * lim), -lim, lim - 1) / lim if width else w

def train(x, y, width, start, seed):
    """Adam on the logistic loss. The forward pass uses rounded weights, the update the unrounded ones."""
    rng = np.random.default_rng(seed)
    p = [a.astype(np.float32) for a in start]  # w1, w2, and the output's scale, which is not in the hardware
    m, v = [0 * a for a in p], [0 * a for a in p]
    share = np.where(y, 0.5 / y.mean(), 0.5 / (1 - y.mean())).astype(np.float32)
    for k in range(1, STEPS + 1):
        i = rng.integers(len(x), size=BATCH)
        w1, w2, xb = rounded(p[0], width), rounded(p[1], width), x[i]
        h, o = net(w1, w2, xb, width)
        o, h = o / 256, h / 256
        g = (1 / (1 + np.exp(-np.clip(o * p[2], -30, 30))) - y[i]) * share[i] / BATCH
        back = (g * p[2])[:, None] * w2[:-1] * ((h > 0) & ((h * 256 < sm.H_MAX) | (width is None)))
        grads = [back.T @ xb / 256, np.append(h.T @ g, g.sum()) * p[2], (g * o).sum()]
        rate = 0.01 * (1 + np.cos(np.pi * k / STEPS)) / 2
        for j, gr in enumerate(grads):
            m[j], v[j] = 0.9 * m[j] + 0.1 * gr, 0.999 * v[j] + 0.001 * gr ** 2
            p[j] = p[j] - rate * m[j] / (1 - 0.9 ** k) / (np.sqrt(v[j] / (1 - 0.999 ** k)) + 1e-8)
        if width:
            p[0], p[1] = np.clip(p[0], -1, 1), np.clip(p[1], -1, 1)
    return p

def loss(p, x, y):
    o = net(p[0], p[1], x, None)[1] / 256 * p[2]
    e = np.logaddexp(0, np.where(y, -o, o))
    return (e[y].mean() + e[~y].mean()) / 2

def rescale(p):
    """The same function with every weight in [-1, 1]: ReLU lets a hidden unit's scale move to its output weight."""
    c = np.abs(p[0]).max(1) + 1e-9
    w2 = np.append(p[1][:-1] * c, p[1][-1])
    return [p[0] / c[:, None], w2 / np.abs(w2).max(), p[2] * np.abs(w2).max()]

def fit_mlp(x, y, seed):
    """{width: (w1, w2)}: the best of several floating-point runs, then further training at each width from there"""
    def start(rng):
        return [rng.normal(0, 0.5, (sm.N_HID, sm.N_IN + 1)), rng.normal(0, 0.5, sm.N_HID + 1), np.array(1.0)]
    runs = [train(x, y, None, start(np.random.default_rng([seed, s])), s) for s in range(STARTS)]
    best = rescale(min(runs, key=lambda p: loss(p, x, y)))
    return {None: best[:2]} | {w: [rounded(a, w) for a in train(x, y, w, best, seed)[:2]] for w in WIDTHS}

def mlp_score(w1, w2, x, width):
    """Largest k for which the pixel is changed with output bias top - k (in steps of 1 / lim); -1 if none"""
    lim = 1 << ((width or 10) - 1)
    y = np.concatenate([net(w1, np.append(w2[:-1], 0), t, width)[1] for t in x]).reshape(x.shape[:2]) * lim
    lowest = np.floor(-y / sm.BIAS) + 1  # changed if bias * 256 + y > 0
    return np.clip(lim - 1 - lowest, -1, 2 * lim - 1).astype(np.int16), 2 * lim

# Tile decisions
def counts(score, n, keep):
    """Per tile and threshold k = 0 ... n - 1: how many kept pixels have score >= k"""
    out = np.stack([np.bincount(s[k] + 1, minlength=n + 1) for s, k in zip(score, keep)])
    return out[:, ::-1].cumsum(1)[:, ::-1][:, 1:]

def rates(flag, y):
    """Detection and false-alarm rate; y is 1 burned, 0 fire-free, -1 not scored"""
    return flag[y == 1].mean(0), flag[y == 0].mean(0)

def tune(c, n_valid, y):
    """(k, P) with the best balanced accuracy in C6. Of equally good pairs, the middle one."""
    det, fa = rates((c[:, :, None] << 16) > P_RAW * n_valid[:, None, None], y)
    good = np.argwhere(np.isclose(det - fa, (det - fa).max()))
    k, p = good[len(good) // 2]
    return int(k), int(P_RAW[p])

def score_decider(name, width, tables, t):
    """tables[fold]: (counts of valid pixels, of burned ones, of unburned ones), from the model fitted without
    that fold. Returns rows for the CSV, {f: flag of each tile when its fold is left out}, and (k, P) per fold."""
    rows, flags, chosen = [], {}, []
    n_valid = tables[0][0][1]
    for f in F_ALL:
        y = np.where(t.fire_free == 1, 0, np.where(t.burned_frac >= f, 1, -1))
        flag, fit, px = np.zeros(len(t), bool), [], np.zeros((2, 2))
        for fold, ((c, _), *pixel) in enumerate(tables):
            test = (t.fold == fold).to_numpy()
            k, P = tune(c[~test], n_valid[~test], y[~test])
            all_flags = (c[:, k] << 16) > P * n_valid
            flag[test] = all_flags[test]
            det, fa = rates(all_flags[~test], y[~test])
            fit.append((det + 1 - fa) / 2)
            px += [(a[test, k].sum(), n[test].sum()) for a, n in pixel]
            if f == F_MAIN:
                chosen.append((k, P))
        det, fa = rates(flag, y)
        flags[f] = flag
        rows.append(dict(decider=name, width=width or "", f=f, burned=(y == 1).sum(), fire_free=(y == 0).sum(),
                         detection=det, false_alarm=fa, balanced=(det + 1 - fa) / 2, balanced_train=np.mean(fit),
                         pixel_detection=px[0, 0] / px[0, 1], pixel_false_alarm=px[1, 0] / px[1, 1]))
    return rows, flags, chosen

def gain(t, a, b, n=2000):
    """Balanced accuracy of flags b minus a at f = F_MAIN, with a 95% range from redrawing whole Sentinel-2 tiles"""
    y = np.where(t.fire_free == 1, 0, np.where(t.burned_frac >= F_MAIN, 1, -1))
    diff = lambda i: np.subtract(*rates(b[i], y[i])) / 2 - np.subtract(*rates(a[i], y[i])) / 2
    place = [np.flatnonzero(t.place == p) for p in t.place.unique()]
    rng = np.random.default_rng(0)
    d = [diff(np.concatenate([place[j] for j in rng.integers(len(place), size=len(place))])) for _ in range(n)]
    return diff(np.arange(len(t))), *np.nanpercentile(d, [2.5, 97.5])

def main(folder=CROPS, out=ROOT):
    t, x, rule, valid, burned = load_tiles(folder)
    parts = [valid, valid & burned, valid & ~burned]
    totals = [k.sum(1) for k in parts]
    table = lambda score, n: [(counts(score, n, k), total) for k, total in zip(parts, totals)]
    folds = sorted(t.fold.unique())
    rows, rule_flags, chosen = score_decider("rule", None, [table(rule, T_N)] * len(folds), t)
    params = {"f": F_MAIN, "rule": [dict(T=k * T_STEP, P=P) for k, P in chosen]}
    print(f"{len(t)} tiles\n", pd.DataFrame(rows).round(3).to_string(index=False), flush=True)

    rng, tables, weights = np.random.default_rng(0), {}, []
    pick = np.zeros_like(valid)  # up to PER_TILE burned and unburned pixels of each tile, so that no fire dominates
    for i in range(len(t)):
        for k in parts[1:]:
            j = np.flatnonzero(k[i])
            pick[i, rng.permutation(j)[:PER_TILE]] = True
    for fold in folds:
        use = pick & (t.fold != fold).to_numpy()[:, None]
        weights.append(fit_mlp(x[use], burned[use], int(fold)))
        for w, (w1, w2) in weights[-1].items():
            tables.setdefault(w, []).append(table(*mlp_score(w1, w2, x, w)))
        print(f"fold {fold}: trained", flush=True)

    result = {w: score_decider("mlp", w, tab, t) for w, tab in tables.items()}
    for r, _, _ in result.values():
        rows += r
    table_out = pd.DataFrame(rows).round(4)
    print(table_out[table_out.f == F_MAIN].to_string(index=False))
    fit = {w: next(r["balanced_train"] for r in res[0] if r["f"] == F_MAIN) for w, res in result.items()}
    frozen = next((w for w in WIDTHS if fit[w] >= fit[None] - LOSS_OK), WIDTHS[-1])
    for w in (None, frozen):
        print("MLP{} minus rule, balanced accuracy: {:+.3f} (95% range {:+.3f} to {:+.3f})".format(
            f" at {w} bits" if w else ", floating point", *gain(t, rule_flags[F_MAIN], result[w][1][F_MAIN])))

    lim = 1 << (frozen - 1)
    params |= {"width": frozen, "mlp": []}
    for (w1, w2), (k, P) in zip([m[frozen] for m in weights], result[frozen][2]):
        w2 = np.append(w2[:-1] * lim, lim - 1 - k)
        params["mlp"].append(dict(w1=(w1 * lim).astype(int).tolist(), w2=w2.astype(int).tolist(), P=P))
    (out / "results").mkdir(exist_ok=True)
    table_out.to_csv(out / "results" / "h3_accuracy.csv", index=False)
    (out / "model" / "h3_params.json").write_text(json.dumps(params) + "\n")
    print(f"Frozen width: {frozen} bits")

if __name__ == "__main__":
    main()
