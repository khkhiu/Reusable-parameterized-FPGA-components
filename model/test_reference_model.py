"""Tests for reference_model.py. Run from model/: python -m pytest -q tests"""

import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import reference_model as rm  # noqa: E402

CFGS = [rm.CfgLandslide16, rm.CfgFlood16, rm.CfgLandslide8]
rng = np.random.default_rng(2026)


# registers
def test_register_defaults_raw_bits():
    r16 = rm.landslide_defaults(rm.CfgLandslide16)
    assert r16.T == 3276 and r16.P == 65 and r16.gain[0][0] == 16384
    assert rm.flood_defaults(rm.CfgFlood16).P == 3276
    assert rm.landslide_defaults(rm.CfgLandslide8).T == 12  # floor(0.2 * 64)
    assert r16.V_min == 16384 and r16.invalid_classes == 0x74B


def test_register_out_of_range_raises():
    with pytest.raises(ValueError):
        rm.to_raw_ufixed(4.0, 16, rm.GAIN_FRAC)
    with pytest.raises(ValueError):
        rm.HcaCfg(5, rm.Dir.LOSS)


# U
def test_upsample_mapping():
    lr = rng.integers(0, 12, (rm.LR_H, rm.LR_W))
    hr = rm.u_upsample_scl(lr)
    r, c = np.indices((rm.TILE_H, rm.TILE_W))
    assert np.array_equal(hr, lr[r >> 1, c >> 1])

# C1
def test_c1_offset_and_nodata():
    dn = np.array([[[0, 999, 1000, 65535], [5, 5, 0, 5]],
                   [[1000, 1000, 1000, 1000], [1000, 1000, 1000, 1000]]])
    b, nodata = rm.c1_band_sync(dn, [1000, 0])
    assert b[0, 0].tolist() == [-1000, -1, 0, 64535]
    assert b[1, 0].tolist() == [1000] * 4
    assert nodata[0].tolist() == [True, False, True, False]  # either band = 0
    assert not nodata[1].any()


# C2
def _exact_c2(g, b, o):
    v = Fraction(g * b, 1 << 14) + o + Fraction(1, 2)
    return min(max(v.__floor__(), rm.BAND_MIN), rm.BAND_MAX)


def test_c2_identity_is_exact():
    b = np.arange(rm.BAND_MIN, rm.BAND_MAX + 1).reshape(1, 1, -1).repeat(2, 0).repeat(2, 1)
    out = rm.c2_harmonise(b, [[16384] * 2] * 2, [[0] * 2] * 2)
    assert np.array_equal(out, b)


def test_c2_round_half_up_and_saturation():
    g, o = [[8192] * 2] * 2, [[0] * 2] * 2  # gain 0.5
    b = np.array([1, -1, 3, -3]).reshape(1, 1, 4).repeat(2, 0).repeat(2, 1)
    assert rm.c2_harmonise(b, g, o)[0, 0].tolist() == [1, 0, 2, -1]  # ties go up
    big = np.full((2, 2, 2), 0)
    big[..., 0], big[..., 1] = rm.BAND_MAX, rm.BAND_MIN
    out = rm.c2_harmonise(big, [[65535] * 2] * 2, [[0] * 2] * 2)
    assert out[0, 0].tolist() == [rm.BAND_MAX, rm.BAND_MIN]


def test_c2_matches_exact_arithmetic():
    n = 20000
    b = rng.integers(rm.BAND_MIN, rm.BAND_MAX + 1, (2, 2, n))
    g = rng.integers(0, 1 << 16, (2, 2))
    o = rng.integers(rm.BOFF_MIN, rm.BOFF_MAX + 1, (2, 2))
    out = rm.c2_harmonise(b, g, o)
    for d in range(2):
        for s in range(2):
            for i in range(0, n, 97):
                assert out[d, s, i] == _exact_c2(int(g[d, s]), int(b[d, s, i]), int(o[d, s]))


# C3
def test_c3_classes():
    k = np.arange(16)
    clear = np.full(16, rm.SclClass.VEGETATION)
    ls = rm.c3_mask_full(k, clear, rm.INVALID_LANDSLIDE)
    fl = rm.c3_mask_full(k, clear, rm.INVALID_FLOOD)
    assert np.flatnonzero(ls).tolist() == [2, 4, 5, 7, 11]
    assert np.flatnonzero(fl).tolist() == [2, 4, 5, 6, 7, 11]  # water valid for flood
    assert not rm.c3_mask_full(clear, k, rm.INVALID_FLOOD)[12:].any()  # both dates needed


# C4
def _exact_nd(cfg, a, b, nodata):
    s, d = a + b, a - b
    if nodata or s <= 0:
        return 0, False
    mag = (Fraction(abs(d) * cfg.ONE, s) + Fraction(1, 2)).__floor__()
    return (1 if d > 0 else -1 if d < 0 else 0) * min(mag, cfg.ONE), True


def _c4_one(cfg, a, b, nodata=False):
    band = np.array([[[a], [b]], [[0], [0]]])
    nd, v = rm.c4_nd(cfg, band, np.array([[nodata], [True]]))
    return int(nd[0, 0]), bool(v[0, 0])


@pytest.mark.parametrize("cfg", CFGS)
def test_c4_matches_exact_arithmetic(cfg):
    n = 20000
    band = rng.integers(rm.BAND_MIN, rm.BAND_MAX + 1, (2, 2, n))
    band[:, :, : n // 2] = rng.integers(-1000, 10000, (2, 2, n // 2))  # realistic range
    nodata = rng.random((2, n)) < 0.05
    nd, valid = rm.c4_nd(cfg, band, nodata)
    for i in range(0, n, 13):
        exp = _exact_nd(cfg, int(band[0, 0, i]), int(band[0, 1, i]), bool(nodata[0, i]))
        assert (int(nd[0, i]), bool(valid[0, i])) == exp


def test_c4_edges():
    c8 = rm.CfgLandslide8  # F = 6, ONE = 64
    assert _c4_one(c8, 65, 63) == (1, True)  # 2/128 * 64 = 1.0 exact
    assert _c4_one(c8, 129, 127) == (1, True)  # 2*64/256 = 0.5 LSB tie -> 1
    assert _c4_one(c8, 127, 129) == (-1, True)  # negative tie -> -1, away from zero
    assert _c4_one(c8, 500, 0) == (64, True)  # +1.0
    assert _c4_one(c8, 0, 500) == (-64, True)  # -1.0
    assert _c4_one(c8, 500, -100) == (64, True)  # |d| > s, clamped
    assert _c4_one(c8, -500, 600) == (-64, True)
    assert _c4_one(c8, 100, -100) == (0, False)  # s = 0
    assert _c4_one(c8, -100, -1) == (0, False)  # s < 0
    assert _c4_one(c8, 3000, 1500, nodata=True) == (0, False)


@pytest.mark.parametrize("cfg", CFGS)
def test_c4_antisymmetric(cfg):
    band = rng.integers(-1000, 20000, (2, 2, 5000))
    swapped = band[:, ::-1]
    nd1, v1 = rm.c4_nd(cfg, band, np.zeros((2, 5000), bool))
    nd2, v2 = rm.c4_nd(cfg, swapped, np.zeros((2, 5000), bool))
    assert np.array_equal(nd1, -nd2) and np.array_equal(v1, v2)


# C5
@pytest.mark.parametrize("cfg", CFGS)
def test_c5_strict_boundaries(cfg):
    T = 1000 if cfg.F_ND > 10 else 12
    deltas = np.array([-T - 1, -T, 0, T, T + 1])
    nd = np.stack([np.zeros_like(deltas), deltas])
    valid = np.ones((2, 5), bool)
    change, v = rm.c5_temporal(cfg, nd, valid, T)
    exp = [True, False, False, False, False] if cfg.DIR == rm.Dir.LOSS else \
          [False, False, False, False, True]
    assert change.tolist() == exp and v.all()
    valid[1, 0] = False
    valid[0, 4] = False
    change, v = rm.c5_temporal(cfg, nd, valid, T)
    assert not change[0] and not change[4] and not v[0] and not v[4]


# C6
def test_c6_decision_boundaries():
    def run(cc, vc, P, V_min=0):
        valid = np.zeros(rm.TILE_PIX, bool); valid[:vc] = True
        change = np.zeros(rm.TILE_PIX, bool); change[:cc] = True
        return rm.c6_tile(change, valid, np.ones(rm.TILE_PIX, bool), P, V_min)
    # P * vc == cc << 16 exactly: strict '>' gives NO_CHANGE; one more change pixel flips it
    assert run(1, 65536, 1).flag == rm.TileFlag.NO_CHANGE
    assert run(2, 65536, 1).flag == rm.TileFlag.CHANGE
    assert run(0, 0, 0).flag == rm.TileFlag.NO_CHANGE
    r = run(100, 16383, 65, V_min=16384)
    assert (r.flag, r.change_count, r.valid_count) == (rm.TileFlag.INSUFFICIENT, 100, 16383)
    assert run(65536, 65536, 65535).flag == rm.TileFlag.CHANGE


def test_c6_mask_gates_changes():
    change = np.ones(10, bool)
    r = rm.c6_tile(change, change, np.arange(10) < 4, P=0, V_min=0)
    assert (r.change_count, r.valid_count) == (4, 4)


# whole pipeline
def test_matches_spec_smoke_tb():
    """Same inputs as hls/spec_smoke/spec_smoke_tb.cpp, run through the real rules.
    The smoke tb drives one 10 m SCL stream for both dates, so C3 is entered after U."""
    cfg = rm.CfgLandslide16
    r = rm.landslide_defaults(cfg)
    i = np.arange(rm.TILE_PIX)
    expected = {0: (rm.TileFlag.CHANGE, 8192, 49152), 1: (rm.TileFlag.NO_CHANGE, 0, 32768)}
    for tile in (0, 1):
        if tile == 0:
            k = i % 8
            nodata, cloud, drop = k == 0, k == 1, k == 2
        else:
            nodata = drop = np.zeros_like(i, bool)
            cloud = i % 2 == 0
        dn = np.stack([[np.where(nodata, 0, 3000), np.full_like(i, 1500)],
                       [np.where(drop, 1500, 3000), np.where(drop, 3000, 1500)]])
        scl = np.where(cloud, rm.SclClass.CLOUD_HIGH, rm.SclClass.VEGETATION)
        b, nd_flag = rm.c1_band_sync(dn, r.l2a_offset)
        b = rm.c2_harmonise(b, r.gain, r.offset)
        nd, ndv = rm.c4_nd(cfg, b, nd_flag)
        chg, cv = rm.c5_temporal(cfg, nd, ndv, r.T)
        mask = rm.c3_mask_full(scl, scl, r.invalid_classes)
        res = rm.c6_tile(chg, cv, mask, r.P, r.V_min)
        assert (res.flag, res.change_count, res.valid_count) == expected[tile]


def _forest_tile(cleared_rows):
    dn = np.empty((2, 2, rm.TILE_H, rm.TILE_W), np.int64)
    dn[:, 0], dn[:, 1] = 4000, 1300  # NIR, red: NDVI ~ 0.9
    dn[1, 0, :cleared_rows], dn[1, 1, :cleared_rows] = 2500, 2200  # bare soil
    return dn


def test_pipeline_clearing_and_cloud():
    cfg = rm.CfgLandslide16
    r = rm.landslide_defaults(cfg)
    clear = np.full((2, rm.LR_H, rm.LR_W), rm.SclClass.VEGETATION)
    out = rm.run_pipeline(cfg, r, _forest_tile(4), clear)
    assert out["tile"] == rm.TileResult(rm.TileFlag.CHANGE, 4 * 256, rm.TILE_PIX)
    cloudy = clear.copy()
    cloudy[rm.T2] = rm.SclClass.CLOUD_MED
    out = rm.run_pipeline(cfg, r, _forest_tile(4), cloudy)
    assert out["tile"] == rm.TileResult(rm.TileFlag.INSUFFICIENT, 0, 0)


def test_min_build_equals_full_at_identity():
    clear = np.full((2, rm.LR_H, rm.LR_W), rm.SclClass.VEGETATION)
    dn = rng.integers(0, 12000, (2, 2, rm.TILE_H, rm.TILE_W))
    full = rm.run_pipeline(rm.CfgLandslide16, rm.landslide_defaults(rm.CfgLandslide16), dn, clear)
    mini = rm.run_pipeline(rm.CfgLandslide16Min, rm.landslide_defaults(rm.CfgLandslide16Min),
                           dn, None, mask_en=False)
    assert full["tile"] == mini["tile"]
    assert np.array_equal(full["nd"], mini["nd"])
