"""Tests for slot_mlp.py and h3_fit.py (made-up tiles, no download)."""

import json, sys
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import h3_fit as h3  # noqa: E402
import reference_model as rm  # noqa: E402
import slot_mlp as sm  # noqa: E402
import variant_d as vd  # noqa: E402

def bands(rng, n=20000):
    """C2 output with ordinary, negative and extreme values, and unchanged pixels (exactly on T = 0)"""
    b = rng.integers(-200, 6000, (2, 2, n))
    b[:, :, :2000] = rng.integers(rm.BAND_MIN, rm.BAND_MAX + 1, (2, 2, 2000))
    b[1, :, 2000:4000] = b[0, :, 2000:4000]
    return b

def weights(rng, width):
    lim = 1 << (width - 1)
    return rng.integers(-lim, lim, (8, 5)), rng.integers(-lim, lim, 9)

def test_rule_score_is_the_exact_rule_at_every_threshold():
    b = bands(np.random.default_rng(0))
    valid = (b.sum(1) > 0).all(0)
    k = h3.rule_score(b, valid)
    for j in range(h3.T_N):
        assert np.array_equal((k >= j)[valid], vd.loss(h3.CFG, "d1", b, j * h3.T_STEP)[valid])

@pytest.mark.parametrize("width", h3.WIDTHS)
def test_training_and_scoring_use_the_integer_model_exactly(width):
    rng = np.random.default_rng(width)
    x, lim = sm.inputs(bands(rng)), 1 << (width - 1)
    for _ in range(5):
        w1, w2 = weights(rng, width)
        y = sm.output(w1, w2, width, x)
        scaled = [(w / lim).astype(np.float32) for w in (w1, w2)]
        assert np.array_equal(h3.net(*scaled, x.astype(np.float32), width)[1] * lim, y)
        k, n = h3.mlp_score(*scaled, x.astype(np.float32)[None], width)
        for j in {0, 1, n // 2, n - 1}:
            assert np.array_equal(k[0] >= j, sm.output(w1, np.append(w2[:-1], lim - 1 - j), width, x) > 0)

@pytest.mark.parametrize("width", h3.WIDTHS)
def test_widths_in_the_specification(width):
    lim = 1 << (width - 1)
    a = lim * (4 * 1023 + sm.BIAS)  # largest magnitudes, all weights at -lim
    y = lim * (8 * sm.H_MAX + sm.BIAS)
    assert a <= 1 << (width + 12) and y <= 1 << (width + 13)
    assert a > 1 << (width + 11) and y > 1 << (width + 12)  # and one bit fewer would not do
    x = sm.inputs(np.full((2, 2, 1), 9000))
    assert x.tolist() == [[1023, 1023, 1023, 1023, 256]]
    assert sm.output(np.full((8, 5), lim - 1), np.full(9, -lim), width, x) == [-y]
    with pytest.raises(ValueError):
        sm.output(np.full((8, 5), lim), np.zeros(9, int), width, x)

def test_tuning_uses_c6s_comparison():
    rng = np.random.default_rng(3)
    c, n = rng.integers(0, 3000, (40, 6)), rng.integers(20000, 65537, 40)
    y = np.repeat([1, 0, -1], [15, 15, 10])
    k, P = h3.tune(c, n, y)
    def balanced(k, P):
        flag = np.array([rm.c6_tile(np.arange(rm.TILE_PIX) < a, np.arange(rm.TILE_PIX) < b, True, P, 0).flag == 1
                         for a, b in zip(c[:, k], n)])
        return flag[y == 1].mean() - flag[y == 0].mean()
    assert balanced(k, P) == pytest.approx(max(balanced(i, p) for i in range(6) for p in h3.P_RAW))

@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """30 tiles in 10 places. Fires darken NIR; bare ground does too, but it is bright, so only the MLP can tell."""
    d, rng, rows = tmp_path_factory.mktemp("h3"), np.random.default_rng(0), []
    (d / "model").mkdir()
    for i in range(30):
        free, shape = i % 2, (256, 256)
        nir, swir, mask = np.full((2, *shape), 3000), np.full((2, *shape), 1500), np.zeros(shape, np.uint8)
        swir[1, :60], nir[1, :60], nir[0, :60], swir[0, :60] = 4000, 4000, 6000, 3000  # bare ground, ND falls by 0.33
        if not free:
            mask[100:100 + 4 * i + 20] = 1
            nir[1][mask > 0], swir[1][mask > 0] = 1700, 1600  # ND falls by 0.30
        noise = lambda a: np.clip(a + rng.normal(0, 80, a.shape), 1, None).astype(np.uint16)
        np.savez(d / f"{i}.npz", B08=noise(nir), B12=noise(swir), mask=mask, l2a_offset=[0, 0],
                 SCL=np.full((2, 128, 128), 4, np.uint8))
        rows.append((f"{i}.npz", free, mask.mean(), f"p{i // 3}", i // 3 % 5))
    pd.DataFrame(rows, columns=["file", "fire_free", "burned_frac", "place", "fold"]).to_csv(d / "index.csv", index=False)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(h3, "STEPS", 1200)
        mp.setattr(h3, "WIDTHS", (4, 8))
        h3.main(d, d)
    return d, pd.read_csv(d / "results/h3_accuracy.csv"), json.loads((d / "model/h3_params.json").read_text())

def test_mlp_learns_what_the_rule_cannot(run):
    s = run[1][run[1].f == h3.F_MAIN].set_index(["decider", run[1].width.fillna(0)[run[1].f == h3.F_MAIN]])
    assert s.pixel_false_alarm["rule", 0] > 0.1 or s.pixel_detection["rule", 0] < 0.5
    for w in (0, 8):
        assert s.balanced["mlp", w] == 1 and s.pixel_false_alarm["mlp", w] < 0.01 and s.pixel_detection["mlp", w] > 0.95

def test_saved_parameters_give_the_reported_scores(run):
    """From the .npz files, through the integer models and C6 only."""
    d, scores, p = run
    t, flags = pd.read_csv(d / "index.csv"), {"rule": [], "mlp": []}
    for f, fold in zip(t.file, t.fold):
        dn, scl, regs = rm.crop_inputs(np.load(d / f), h3.CFG, "burn")
        o, m = rm.run_pipeline(h3.CFG, regs, dn, scl), p["mlp"][fold]
        change = {"rule": (vd.loss(h3.CFG, "d1", o["band"], p["rule"][fold]["T"]), p["rule"][fold]["P"]),
                  "mlp": (sm.output(m["w1"], m["w2"], p["width"], sm.inputs(o["band"])) > 0, m["P"])}
        for name, (c, P) in change.items():
            flags[name].append(rm.c6_tile(c, o["chg_valid"], o["mask"], P, regs.V_min).flag == 1)
    y = np.where(t.fire_free == 1, 0, np.where(t.burned_frac >= h3.F_MAIN, 1, -1))
    for name, w in (("rule", scores.width.isna()), ("mlp", scores.width == p["width"])):
        s = scores[(scores.decider == name) & w & (scores.f == h3.F_MAIN)].iloc[0]
        assert h3.rates(np.array(flags[name]), y) == pytest.approx((s.detection, s.false_alarm), abs=1e-4)

def test_a_fold_is_scored_without_using_its_own_labels():
    rng = np.random.default_rng(1)
    t = pd.DataFrame(dict(fold=np.arange(60) % 5, fire_free=np.arange(60) // 5 % 2, burned_frac=0.3))
    c = rng.integers(0, 20000, (60, 8)) * (2 - t.fire_free.to_numpy())[:, None]
    tables = [[(c, np.full(60, 65536))] * 3] * 5
    before = h3.score_decider("x", None, tables, t)[2]
    t.loc[t.fold == 2, "fire_free"] ^= 1
    after = h3.score_decider("x", None, tables, t)[2]
    assert before[2] == after[2] and before != after
