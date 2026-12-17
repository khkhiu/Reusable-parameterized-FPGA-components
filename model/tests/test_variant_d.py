"""Tests for variant_d.py"""

import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import make_fixed_regs as fr  # noqa: E402
import make_vectors as mv  # noqa: E402
import reference_model as rm  # noqa: E402
import variant_d as vd  # noqa: E402

CFG = mv.CONFIGS[vd.CONFIG].cfg
T = rm.landslide_defaults(CFG).T


def _bands(lo, hi, n, seed=0):
    return np.random.default_rng(seed).integers(lo, hi + 1, (2, 2, n), np.int64)


def _valid(b):
    return ((b[:, 0] + b[:, 1]) > 0).all(axis=0)


def _exact(b, T):
    """The rule in exact fractions: ND limited to [-1, 1], not rounded."""
    nd = [max(min(Fraction(int(x - y), int(x + y)), 1), -1) for x, y in b]
    return nd[1] - nd[0] < -Fraction(int(T), CFG.ONE)


@pytest.mark.parametrize("lo, hi", [(-1200, 6000), (-200, 200), (-65536, 65535)])
def test_d1_is_the_exact_rule(lo, hi):
    b = _bands(lo, hi, 4000)
    got = vd.loss(CFG, "d1", b, T)
    want = [_exact(b[..., i], T) for i in np.flatnonzero(_valid(b))]
    assert got[_valid(b)].tolist() == want


@pytest.mark.parametrize("lo, hi", [(-1200, 6000), (-200, 200), (-65535, 65535)])
def test_d2_only_differs_from_d1_next_to_the_threshold(lo, hi):
    b = _bands(lo, hi, 200_000)
    v = _valid(b)
    d1, d2 = (vd.loss(CFG, s, b, T)[v] for s in vd.STEPS)
    for i in np.flatnonzero(d1 != d2)[:50]:
        (a1, b1), (a2, b2) = b[..., np.flatnonzero(v)[i]]
        nd = [max(min((x - y) / (x + y), 1), -1) for x, y in ((a1, b1), (a2, b2))]
        assert abs(nd[1] - nd[0] + T / CFG.ONE) <= 2 ** -vd.U_FRAC / (a2 + b2) * 1.01 + 1e-12
    assert (d1 != d2).mean() < 1e-4


def test_the_limit_on_d_matters():
    """Bands below 0: without C4's clamp the rule would be wrong on many pixels."""
    b = _bands(-1000, 1500, 100_000)
    v = _valid(b)
    s, d = b[:, 0] + b[:, 1], b[:, 0] - b[:, 1]
    no_limit = s[0] * ((d[1] << CFG.F_ND) + T * s[1]) < ((d[0] * s[1]) << CFG.F_ND)
    assert (no_limit != vd.loss(CFG, "d1", b, T))[v].mean() > 0.01


def test_tolerance_counts_flags_and_pixels():
    ok, bad = rm.TileResult(1, 100, 50_000), rm.TileResult(0, 100, 50_000)
    res = vd.within_tolerance([(ok, {"d1": (ok, 5), "d2": (bad, 0)})])
    assert res["d1"][3] and not res["d2"][3]
    assert not vd.within_tolerance([(ok, {"d1": (ok, 6), "d2": (ok, 0)})])["d1"][3]


def test_main_writes_results_for_every_vector(tmp_path, capsys):
    cases = ["block_change", "dark_below_offset", "threshold_boundary"]
    mv.generate(tmp_path, [vd.CONFIG], cases, quiet=True)
    fr.generate(tmp_path)
    assert vd.main(["--vectors", str(tmp_path), "--csv", str(tmp_path / "out.csv")]) == 0
    for c in cases + ["fixed_regs"]:
        flag, _, valid = np.fromfile(tmp_path / vd.CONFIG / c / "d2_result.u32", "<u4")
        want = np.fromfile(tmp_path / vd.CONFIG / c / "c6_result.u32", "<u4")
        assert (flag, valid) == (want[0], want[2])
    assert len((tmp_path / "out.csv").read_text().splitlines()) == 5
    assert "within tolerance" in capsys.readouterr().out
