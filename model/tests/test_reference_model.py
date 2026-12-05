"""Tests for reference_model.py. Run from model/: python -m pytest -q tests"""

import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import reference_model as rm  # noqa: E402

CFGS = {"CfgLandslide16": rm.CfgLandslide16, "CfgFlood16": rm.CfgFlood16,
        "CfgLandslide8": rm.CfgLandslide8}
each_config = pytest.mark.parametrize("cfg", list(CFGS.values()), ids=list(CFGS))
rng = np.random.default_rng(2026)


# Independent versions of the rules, using exact fractions instead of the model's integer tricks
def exact_c2(g, b, o):
    v = Fraction(g * b, 1 << 14) + o + Fraction(1, 2)
    return min(max(v.__floor__(), rm.BAND_MIN), rm.BAND_MAX)


def exact_nd(cfg, a, b, nodata):
    s, d = a + b, a - b
    if nodata or s <= 0:
        return 0, False
    mag = (Fraction(abs(d) * cfg.ONE, s) + Fraction(1, 2)).__floor__()
    return (1 if d > 0 else -1 if d < 0 else 0) * min(mag, cfg.ONE), True


def c4_one_pixel(cfg, a, b, nodata=False):
    band = np.array([[[a], [b]], [[0], [0]]])
    nd, v = rm.c4_nd(cfg, band, np.array([[nodata], [True]]))
    return int(nd[0, 0]), bool(v[0, 0])


class TestRegisters:
    def test_defaults_have_the_expected_raw_bits(self):
        """Host doubles truncate: T 0.2 -> 3276, P 0.001 -> 65, gain 1.0 -> 16384."""
        r16 = rm.landslide_defaults(rm.CfgLandslide16)
        assert r16.T == 3276 and r16.P == 65 and r16.gain[0][0] == 16384
        assert r16.V_min == 16384 and r16.invalid_classes == 0x74B

    def test_flood_default_P_is_0_05(self):
        assert rm.flood_defaults(rm.CfgFlood16).P == 3276

    def test_8_bit_config_truncates_T_to_12(self):
        """floor(0.2 * 64) = 12, i.e. T is really 0.1875 at W_ND = 8."""
        assert rm.landslide_defaults(rm.CfgLandslide8).T == 12

    def test_out_of_range_values_are_rejected(self):
        with pytest.raises(ValueError):
            rm.to_raw_ufixed(4.0, 16, rm.GAIN_FRAC)  # gain_t holds [0, 4)
        with pytest.raises(ValueError):
            rm.HcaCfg(5, rm.Dir.LOSS)  # W_ND below 6


class TestU_Upsample:
    def test_each_20m_pixel_becomes_a_2x2_block(self):
        lr = rng.integers(0, 12, (rm.LR_H, rm.LR_W))
        hr = rm.u_upsample_scl(lr)
        r, c = np.indices((rm.TILE_H, rm.TILE_W))
        assert np.array_equal(hr, lr[r >> 1, c >> 1])


class TestC1_BandSync:
    dn = np.array([[[0, 999, 1000, 65535], [5, 5, 0, 5]],
                   [[1000, 1000, 1000, 1000], [1000, 1000, 1000, 1000]]])

    def test_subtracts_each_dates_own_offset(self):
        b, _ = rm.c1_band_sync(self.dn, [1000, 0])
        assert b[0, 0].tolist() == [-1000, -1, 0, 64535]  # T1 offset 1000, can go negative
        assert b[1, 0].tolist() == [1000] * 4  # T2 offset 0

    def test_nodata_when_either_band_is_zero(self):
        _, nodata = rm.c1_band_sync(self.dn, [1000, 0])
        assert nodata[0].tolist() == [True, False, True, False]
        assert not nodata[1].any()


class TestC2_Harmonise:
    def test_gain_1_offset_0_is_an_exact_identity(self):
        """Every band value from -65536 to 65535 passes through unchanged."""
        b = np.arange(rm.BAND_MIN, rm.BAND_MAX + 1).reshape(1, 1, -1).repeat(2, 0).repeat(2, 1)
        assert np.array_equal(rm.c2_harmonise(b, [[16384] * 2] * 2, [[0] * 2] * 2), b)

    def test_ties_round_up(self):
        """Gain 0.5: 0.5 -> 1, -0.5 -> 0, 1.5 -> 2, -1.5 -> -1."""
        b = np.array([1, -1, 3, -3]).reshape(1, 1, 4).repeat(2, 0).repeat(2, 1)
        assert rm.c2_harmonise(b, [[8192] * 2] * 2, [[0] * 2] * 2)[0, 0].tolist() == [1, 0, 2, -1]

    def test_saturates_at_both_ends_of_band_t(self):
        big = np.zeros((2, 2, 2), np.int64)
        big[..., 0], big[..., 1] = rm.BAND_MAX, rm.BAND_MIN
        out = rm.c2_harmonise(big, [[65535] * 2] * 2, [[0] * 2] * 2)
        assert out[0, 0].tolist() == [rm.BAND_MAX, rm.BAND_MIN]

    def test_matches_exact_fraction_arithmetic_on_random_inputs(self):
        n = 20000
        b = rng.integers(rm.BAND_MIN, rm.BAND_MAX + 1, (2, 2, n))
        g = rng.integers(0, 1 << 16, (2, 2))
        o = rng.integers(rm.BOFF_MIN, rm.BOFF_MAX + 1, (2, 2))
        out = rm.c2_harmonise(b, g, o)
        for d in range(2):
            for s in range(2):
                for i in range(0, n, 97):
                    assert out[d, s, i] == exact_c2(int(g[d, s]), int(b[d, s, i]), int(o[d, s]))


class TestC3_Mask:
    k = np.arange(16)
    clear = np.full(16, rm.SclClass.VEGETATION)

    def test_landslide_drops_nodata_saturated_cloud_shadow_and_water(self):
        """Survivors: 2 dark, 4 vegetation, 5 not vegetated, 7 unclassified, 11 snow."""
        assert np.flatnonzero(rm.c3_mask_full(self.k, self.clear, rm.INVALID_LANDSLIDE)).tolist() \
            == [2, 4, 5, 7, 11]

    def test_flood_also_keeps_water(self):
        assert np.flatnonzero(rm.c3_mask_full(self.k, self.clear, rm.INVALID_FLOOD)).tolist() \
            == [2, 4, 5, 6, 7, 11]

    def test_undefined_codes_12_to_15_are_always_invalid(self):
        assert not rm.c3_mask_full(self.clear, self.k, rm.INVALID_FLOOD)[12:].any()

    def test_pixel_must_be_valid_on_both_dates(self):
        cloud = np.full(16, rm.SclClass.CLOUD_HIGH)
        assert not rm.c3_mask_full(self.clear, cloud, rm.INVALID_FLOOD).any()


C4_EDGES = [  # (a, b, nodata) -> (nd raw, valid), at W_ND = 8 (F = 6, 1.0 = 64)
    ("exact 1 LSB, no rounding", 65, 63, False, (1, True)),
    ("positive tie rounds away from zero", 129, 127, False, (1, True)),
    ("negative tie rounds away from zero", 127, 129, False, (-1, True)),
    ("exactly +1.0", 500, 0, False, (64, True)),
    ("exactly -1.0", 0, 500, False, (-64, True)),
    ("clamped to +1.0 when a band is negative", 500, -100, False, (64, True)),
    ("clamped to -1.0 when a band is negative", -500, 600, False, (-64, True)),
    ("A + B = 0 is invalid", 100, -100, False, (0, False)),
    ("A + B < 0 is invalid", -100, -1, False, (0, False)),
    ("no-data pixel is invalid", 3000, 1500, True, (0, False)),
]


class TestC4_NormalisedDifference:
    @pytest.mark.parametrize("a,b,nodata,expected", [e[1:] for e in C4_EDGES],
                             ids=[e[0] for e in C4_EDGES])
    def test_edge_case(self, a, b, nodata, expected):
        assert c4_one_pixel(rm.CfgLandslide8, a, b, nodata) == expected

    @each_config
    def test_matches_exact_fraction_arithmetic_on_random_inputs(self, cfg):
        n = 20000
        band = rng.integers(rm.BAND_MIN, rm.BAND_MAX + 1, (2, 2, n))
        band[:, :, : n // 2] = rng.integers(-1000, 10000, (2, 2, n // 2))  # realistic range
        nodata = rng.random((2, n)) < 0.05
        nd, valid = rm.c4_nd(cfg, band, nodata)
        for i in range(0, n, 13):
            exp = exact_nd(cfg, int(band[0, 0, i]), int(band[0, 1, i]), bool(nodata[0, i]))
            assert (int(nd[0, i]), bool(valid[0, i])) == exp

    @each_config
    def test_swapping_the_bands_negates_the_result(self, cfg):
        band = rng.integers(-1000, 20000, (2, 2, 5000))
        nd1, v1 = rm.c4_nd(cfg, band, np.zeros((2, 5000), bool))
        nd2, v2 = rm.c4_nd(cfg, band[:, ::-1], np.zeros((2, 5000), bool))
        assert np.array_equal(nd1, -nd2) and np.array_equal(v1, v2)


class TestC5_Temporal:
    @each_config
    def test_change_needs_a_strict_crossing_of_T(self, cfg):
        """Deltas -T-1, -T, 0, T, T+1: only -T-1 (loss) or T+1 (gain) count."""
        T = 1000 if cfg.F_ND > 10 else 12
        nd = np.stack([np.zeros(5, np.int64), np.array([-T - 1, -T, 0, T, T + 1])])
        change, v = rm.c5_temporal(cfg, nd, np.ones((2, 5), bool), T)
        exp = [True, False, False, False, False] if cfg.DIR == rm.Dir.LOSS else \
              [False, False, False, False, True]
        assert change.tolist() == exp and v.all()

    @each_config
    def test_invalid_on_either_date_means_no_change(self, cfg):
        T = 12
        nd = np.stack([np.zeros(2, np.int64), np.array([-100, 100])])
        valid = np.array([[True, False], [False, True]])
        change, v = rm.c5_temporal(cfg, nd, valid, T)
        assert not change.any() and not v.any()


class TestC6_Tile:
    @staticmethod
    def run(cc, vc, P, V_min=0):
        valid = np.zeros(rm.TILE_PIX, bool)
        valid[:vc] = True
        change = np.zeros(rm.TILE_PIX, bool)
        change[:cc] = True
        return rm.c6_tile(change, valid, np.ones(rm.TILE_PIX, bool), P, V_min)

    def test_exactly_at_P_is_no_change(self):
        """(1 << 16) == 1 * 65536: strict '>' means NO_CHANGE."""
        assert self.run(1, 65536, 1).flag == rm.TileFlag.NO_CHANGE

    def test_one_pixel_above_P_is_change(self):
        assert self.run(2, 65536, 1).flag == rm.TileFlag.CHANGE

    def test_below_V_min_is_insufficient_and_counts_still_reported(self):
        r = self.run(100, 16383, 65, V_min=16384)
        assert (r.flag, r.change_count, r.valid_count) == (rm.TileFlag.INSUFFICIENT, 100, 16383)

    def test_empty_tile_with_V_min_0_is_no_change(self):
        assert self.run(0, 0, 0).flag == rm.TileFlag.NO_CHANGE

    def test_full_tile_at_largest_P_counts_without_overflow(self):
        assert self.run(65536, 65536, 65535).flag == rm.TileFlag.CHANGE

    def test_masked_pixels_are_not_counted(self):
        change = np.ones(10, bool)
        r = rm.c6_tile(change, change, np.arange(10) < 4, P=0, V_min=0)
        assert (r.change_count, r.valid_count) == (4, 4)


def forest_tile(cleared_rows):
    dn = np.empty((2, 2, rm.TILE_H, rm.TILE_W), np.int64)
    dn[:, 0], dn[:, 1] = 4000, 1300  # NIR, red: vegetation
    dn[1, 0, :cleared_rows], dn[1, 1, :cleared_rows] = 2500, 2200  # bare soil on T2
    return dn


class TestWholePipeline:
    def test_gives_the_spec_smoke_testbench_counts(self):
        """Same inputs as hls/spec_smoke/spec_smoke_tb.cpp, through the real rules. The smoke
        testbench drives one 10 m SCL stream for both dates, so C3 is entered after U."""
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

    def test_cleared_strip_raises_change(self):
        cfg = rm.CfgLandslide16
        clear = np.full((2, rm.LR_H, rm.LR_W), rm.SclClass.VEGETATION)
        out = rm.run_pipeline(cfg, rm.landslide_defaults(cfg), forest_tile(4), clear)
        assert out["tile"] == rm.TileResult(rm.TileFlag.CHANGE, 4 * 256, rm.TILE_PIX)

    def test_cloudy_post_image_is_insufficient_not_no_change(self):
        cfg = rm.CfgLandslide16
        scl = np.full((2, rm.LR_H, rm.LR_W), rm.SclClass.VEGETATION)
        scl[rm.T2] = rm.SclClass.CLOUD_MED
        out = rm.run_pipeline(cfg, rm.landslide_defaults(cfg), forest_tile(4), scl)
        assert out["tile"] == rm.TileResult(rm.TileFlag.INSUFFICIENT, 0, 0)

    def test_minimal_build_matches_full_build_at_identity_settings(self):
        """CfgLandslide16Min (no C2, all-valid C3) equals the full pipeline on a clear tile."""
        clear = np.full((2, rm.LR_H, rm.LR_W), rm.SclClass.VEGETATION)
        dn = rng.integers(0, 12000, (2, 2, rm.TILE_H, rm.TILE_W))
        full = rm.run_pipeline(rm.CfgLandslide16, rm.landslide_defaults(rm.CfgLandslide16), dn, clear)
        mini = rm.run_pipeline(rm.CfgLandslide16Min, rm.landslide_defaults(rm.CfgLandslide16Min),
                               dn, None, mask_en=False)
        assert full["tile"] == mini["tile"] and np.array_equal(full["nd"], mini["nd"])
