"""Tests for make_vectors.py"""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import make_vectors as mv  # noqa: E402
import reference_model as rm  # noqa: E402

H, W = rm.TILE_H, rm.TILE_W


@pytest.fixture(scope="module")
def vec(tmp_path_factory):
    root = tmp_path_factory.mktemp("vectors")
    mv.generate(root, list(mv.CONFIGS), list(mv.CASES), quiet=True)
    return root


def _read(d, fname, dtype, shape):
    a = np.fromfile(d / fname, dtype=np.dtype(dtype))
    return a.reshape(shape)


def _case_dirs(root):
    return sorted(p.parent for p in root.glob("*/*/meta.json"))


def test_every_config_gets_its_cases(vec):
    """14 cases each; the minimal build skips the four that need C3 and the one that needs C2."""
    n = {c: len(list((vec / c).iterdir())) for c in mv.CONFIGS}
    assert n == {"CfgLandslide16": 14, "CfgFlood16": 14, "CfgLandslide8": 14,
                 "CfgLandslide16Min": 9}


def test_every_file_recomputes_from_its_inputs(vec):
    """Re-read every vector from disk and recompute each stage from the inputs alone."""
    for d in _case_dirs(vec):
        meta = json.loads((d / "meta.json").read_text())
        c = meta["config"]
        cfg = rm.HcaCfg(c["W_ND"], rm.Dir[c["DIR"]], c["HARM_EN"])
        rr = meta["regs_raw"]
        dn = np.stack([[_read(d, f"dn_{s}_{t}.u16", "<u2", (H, W)) for s in "ab"]
                       for t in ("t1", "t2")]).astype(np.int64)
        scl = np.stack([_read(d, f"scl_{t}.u8", "u1", (rm.LR_H, rm.LR_W))
                        for t in ("t1", "t2")]).astype(np.int64)
        b, nodata = rm.c1_band_sync(dn, rr["l2a_offset"])
        assert np.array_equal(_read(d, "c1_band.i32", "<i4", (H, W, 2, 2)), np.moveaxis(b, (0, 1), (-2, -1)))
        assert np.array_equal(_read(d, "c1_nodata.u8", "u1", (H, W, 2)), np.moveaxis(nodata, 0, -1))
        if cfg.HARM_EN:
            b = rm.c2_harmonise(b, rr["gain"], rr["offset"])
            assert np.array_equal(_read(d, "c2_band.i32", "<i4", (H, W, 2, 2)), np.moveaxis(b, (0, 1), (-2, -1)))
        else:
            assert not (d / "c2_band.i32").exists()
        if c["mask_en"]:
            for i, t in enumerate(("t1", "t2")):
                assert np.array_equal(_read(d, f"u_scl_{t}.u8", "u1", (H, W)), rm.u_upsample_scl(scl[i]))
            mask = rm.c3_mask(scl[0], scl[1], rr["invalid_classes"])
            assert np.array_equal(_read(d, "c3_valid.u8", "u1", (H, W)), mask)
        else:
            mask = np.ones((H, W), bool)
            assert not (d / "c3_valid.u8").exists()
        nd, ndv = rm.c4_nd(cfg, b, nodata)
        assert np.array_equal(_read(d, "c4_nd.i32", "<i4", (H, W, 2)), np.moveaxis(nd, 0, -1))
        assert np.array_equal(_read(d, "c4_valid.u8", "u1", (H, W, 2)), np.moveaxis(ndv, 0, -1))
        chg, cv = rm.c5_temporal(cfg, nd, ndv, rr["T"])
        assert np.array_equal(_read(d, "c5_change.u8", "u1", (H, W)), chg)
        assert np.array_equal(_read(d, "c5_valid.u8", "u1", (H, W)), cv)
        res = rm.c6_tile(chg, cv, mask, rr["P"], rr["V_min"])
        assert _read(d, "c6_result.u32", "<u4", (3,)).tolist() == \
            [res.flag, res.change_count, res.valid_count]
        e = meta["expected"]
        assert (rm.TileFlag[e["flag"]], e["change_count"], e["valid_count"]) == \
            (res.flag, res.change_count, res.valid_count)


def test_file_sizes_and_hashes_match_meta_json(vec):
    import hashlib
    for d in _case_dirs(vec):
        meta = json.loads((d / "meta.json").read_text())
        for fname, info in meta["files"].items():
            data = (d / fname).read_bytes()
            assert len(data) == info["count"] * np.dtype(info["dtype"]).itemsize
            assert hashlib.sha256(data).hexdigest() == info["sha256"]


def test_manifest_lists_every_vector(vec):
    man = json.loads((vec / "MANIFEST.json").read_text())
    assert man["spec_version"] == rm.SPEC_VERSION
    assert len(man["vectors"]) == len(_case_dirs(vec))


def test_same_code_gives_the_same_bytes(vec, tmp_path):
    mv.generate(tmp_path, ["CfgLandslide8"], ["nd_edges", "random_full_range"], quiet=True)
    for case in ("nd_edges", "random_full_range"):
        for f in (tmp_path / "CfgLandslide8" / case).iterdir():
            assert f.read_bytes() == (vec / "CfgLandslide8" / case / f.name).read_bytes(), f.name


def test_every_flag_appears_for_every_config(vec):
    """Across the set, every flag appears, for every config."""
    man = json.loads((vec / "MANIFEST.json").read_text())
    for cfg in mv.CONFIGS:
        flags = {v["expected"]["flag"] for k, v in man["vectors"].items() if k.startswith(cfg + "/")}
        need = {"NO_CHANGE", "CHANGE", "INSUFFICIENT"} if mv.CONFIGS[cfg].mask_en else {"NO_CHANGE", "CHANGE"}
        assert need <= flags, cfg


def test_tie_pairs_are_exact_rounding_ties():
    for cfg in (rm.CfgLandslide16, rm.CfgLandslide8):
        pairs = mv._tie_pairs(cfg)
        assert len(pairs) == 24
        for a, b in pairs:
            s, d = a + b, abs(a - b)
            assert s > 0 and d <= s and (2 * d * cfg.ONE) % (2 * s) == s
    assert mv._tie_pairs(rm.HcaCfg(18, rm.Dir.LOSS)) == []  # impossible at F = 16


def test_self_check_rejects_a_case_that_misses_its_target():
    t = mv.CONFIGS["CfgLandslide16"]
    case = mv.case_block_change(t, np.random.default_rng(0), t.defaults(t.cfg))
    case.expect["change_count"] = 4095
    with pytest.raises(AssertionError):
        mv.check_case("block_change", t, case, mv.run_case(t, case))


def test_real_crop_bands_routed_per_hazard_and_offsets_kept(tmp_path):
    rng = np.random.default_rng(1)
    bands = {f"B{b:02d}": rng.integers(1, 9000, (2, H, W)).astype(np.uint16) for b in (3, 4, 8)}
    np.savez(tmp_path / "pair1.npz", SCL=np.full((2, rm.LR_H, rm.LR_W), 4, np.uint8),
             l2a_offset=np.array([1000, 0]), **bands)
    out = tmp_path / "vec"
    mv.generate(out, ["CfgLandslide16", "CfgFlood16"], [], real=[tmp_path], quiet=True)
    for cfg, (a, b) in (("CfgLandslide16", (8, 4)), ("CfgFlood16", (3, 8))):
        d = out / cfg / "real_pair1"
        assert np.array_equal(_read(d, "dn_a_t2.u16", "<u2", (H, W)), bands[f"B{a:02d}"][1])
        assert np.array_equal(_read(d, "dn_b_t1.u16", "<u2", (H, W)), bands[f"B{b:02d}"][0])
        assert json.loads((d / "meta.json").read_text())["regs_raw"]["l2a_offset"] == [1000, 0]


def test_real_crops_only_go_to_configs_of_their_hazard(tmp_path):
    rng = np.random.default_rng(2)
    for name, hazard in (("ls", "landslide"), ("fl", "flood")):
        bands = {f"B{b:02d}": rng.integers(1, 9000, (2, H, W)).astype(np.uint16) for b in (3, 4, 8)}
        np.savez(tmp_path / f"{name}.npz", SCL=np.full((2, rm.LR_H, rm.LR_W), 4, np.uint8),
                 l2a_offset=np.array([1000, 1000]), meta=np.array(json.dumps({"hazard": hazard})), **bands)
    out = tmp_path / "vec"
    mv.generate(out, ["CfgLandslide16", "CfgLandslide16Min", "CfgFlood16"], [],
                real=[tmp_path / "ls.npz", tmp_path / "fl.npz"], quiet=True)
    got = sorted(str(p.parent.relative_to(out)) for p in out.glob("*/*/meta.json"))
    assert got == ["CfgFlood16/real_fl", "CfgLandslide16/real_ls", "CfgLandslide16Min/real_ls"]
