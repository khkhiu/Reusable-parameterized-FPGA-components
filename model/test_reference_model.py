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


