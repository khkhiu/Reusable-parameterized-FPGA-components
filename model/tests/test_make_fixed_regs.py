"""Tests for make_fixed_regs.py"""

import copy
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import make_fixed_regs as fr  # noqa: E402
import make_vectors as mv  # noqa: E402


@pytest.fixture(scope="module")
def vec(tmp_path_factory):
    root = tmp_path_factory.mktemp("vectors")
    mv.generate(root, ["CfgLandslide16"], ["block_change", "p_boundary_equal", "harmonise_random"], quiet=True)
    fr.generate(root)
    return root


def _structs(root):
    text = (root / "CfgLandslide16" / "fixed_regs.h").read_text()
    return text, {n: {k: int(v) for k, v in re.findall(r"static const int (\w+) = (-?\d+);", body)}
                  for n, body in re.findall(r"struct (\w+) \{(.*?)\};", text, re.S)}


def test_header_has_every_register_set_once(vec):
    text, structs = _structs(vec)
    want = {p.parent.name: fr.constants(json.loads(p.read_text())["regs_raw"])
            for p in (vec / "CfgLandslide16").glob("*/meta.json")}
    assert len(structs) == 4 and len({tuple(s.items()) for s in structs.values()}) == 4
    assert all(c in structs.values() for c in want.values())
    assert structs["FixedRegs"] == want["fixed_regs"]
    assert set(re.findall(r"X\((\w+)\)", text.split("OTHER_REG_SETS(X) ")[1])) == set(structs) - {"FixedRegs"}


def test_fixed_vector_notices_small_coefficient_errors(vec):
    """Change any one gain by 1% or any one offset by 5 DN: the change count must move."""
    cfg, case = mv.CONFIGS["CfgLandslide16"].cfg, fr.build_case(fr.load_regs())
    count = lambda r: mv.rm.run_pipeline(cfg, r, case.dn, case.scl)["tile"].change_count
    good = count(case.regs)
    for _, d, s in fr.SLOTS:
        for reg, step in (("gain", 164), ("offset", 5)):
            r = copy.deepcopy(case.regs)
            getattr(r, reg)[d][s] += step
            assert count(r) != good, (reg, d, s)


def test_fixed_vector_notices_mask_and_nodata_faults():
    cfg, case = mv.CONFIGS["CfgLandslide16"].cfg, fr.build_case(fr.load_regs())
    run = lambda dn, scl: mv.rm.run_pipeline(cfg, case.regs, dn, scl)["tile"].valid_count
    good = run(case.dn, case.scl)
    for d in (0, 1):
        scl = case.scl.copy()
        scl[d] = np.roll(scl[d], 1, axis=1)  # one column late
        assert run(case.dn, scl) != good
        for s in (0, 1):
            dn = case.dn.copy()
            dn[d, s][dn[d, s] == 0] = 1  # no-data missed
            assert run(dn, case.scl) != good, (d, s)


def test_fixed_vector_is_added_to_the_manifest(vec):
    assert len(json.loads((vec / "MANIFEST.json").read_text())["vectors"]) == 4


def test_running_twice_changes_nothing(vec):
    before = (vec / "CfgLandslide16" / "fixed_regs.h").read_text()
    fr.generate(vec)
    assert (vec / "CfgLandslide16" / "fixed_regs.h").read_text() == before


def test_identity_coefficients_are_rejected(tmp_path):
    p = tmp_path / "r.json"
    p.write_text('{"source": "x", "gain": [[16384, 16000], [16500, 16600]], "offset": [[0, 1], [1, 1]]}')
    with pytest.raises(ValueError, match="t1_a"):
        fr.load_regs(p)
