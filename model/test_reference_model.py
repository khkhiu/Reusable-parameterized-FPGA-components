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


