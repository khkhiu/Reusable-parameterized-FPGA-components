"""Tests for make_slot_vectors.py: are the files right, and would they catch a wrong slot?"""

import json, re, sys
from pathlib import Path
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import make_slot_vectors as ms  # noqa: E402
import reference_model as rm  # noqa: E402
import slot_mlp as sm  # noqa: E402
import variant_d as vd  # noqa: E402

RULES, MLPS, WIDTH = ms.load_sets()
F, LIM = ms.F, 1 << (WIDTH - 1)

@pytest.fixture(scope="module")
def cases(tmp_path_factory):
    """{case: (folder, band, valid, regs)}, from the files alone"""
    root = tmp_path_factory.mktemp("v")
    ms.generate(root)
    out = {}
    for d in sorted(p for p in (root / ms.NAME).iterdir() if p.is_dir()):
        regs, dn, scl = vd.read_case(d)
        band = np.fromfile(d / "c2_band.i32", "<i4").reshape(-1, 2, 2).transpose(1, 2, 0).astype(np.int64)
        nodata = np.fromfile(d / "c1_nodata.u8", "u1").reshape(-1, 2).any(1)
        out[d.name] = d, band, ~nodata & (band.sum(1) > 0).all(0), regs
    return out

def slot(d, n):
    return np.fromfile(d / f"{n}_slot.u8", "u1")

# A second way to write both deciders, from the specification, with places to plant a bug
def wrap(v, bits):
    return ((v + (1 << (bits - 1))) & ((1 << bits) - 1)) - (1 << (bits - 1))

def mlp(w1, w2, b, clip=8191, relu=True, h_max=1023, a_bits=WIDTH + 13, y_bits=WIDTH + 14, zero=False,
        bias=256, order=(0, 1, 2, 3), drop=3):
    b = b.reshape(4, -1)[list(order)]
    x = [np.minimum(np.maximum(v, 0), clip) >> drop << (drop - 3) for v in b]
    y = int(w2[8]) * bias
    for j in range(8):
        a = wrap(sum(int(w1[j][i]) * x[i] for i in range(4)) + int(w1[j][4]) * bias, a_bits)
        h = np.minimum(np.maximum(a // LIM, 0) if relu else a // LIM, h_max)
        y = y + int(w2[j]) * h
    y = wrap(y, y_bits)
    return y >= 0 if zero else y > 0

def rule(T, b, clamp=True, equal=False, cut=0, u_bits=64):
    s1, s2 = b[0].sum(0), b[1].sum(0)
    d1, d2 = b[0, 0] - b[0, 1], b[1, 0] - b[1, 1]
    if clamp:
        d1, d2 = np.minimum(np.maximum(d1, -s1), s1), np.minimum(np.maximum(d2, -s2), s2)
    u = (d2 * 2 ** F + T * s2) >> cut << cut
    u = wrap(u, u_bits) if u_bits < 64 else u
    return s1 * u <= d1 * s2 * 2 ** F if equal else s1 * u < d1 * s2 * 2 ** F

def test_outputs_match_a_second_implementation(cases):
    for d, band, valid, _ in cases.values():
        for n, (T, _) in RULES.items():
            assert np.array_equal(slot(d, n), (rule(T, band) & valid) + 2 * valid), (d.name, n)
        for n, (w1, w2, _) in MLPS.items():
            assert np.array_equal(slot(d, n), (mlp(w1, w2, band) & valid) + 2 * valid), (d.name, n)

def test_tile_results_follow_from_the_slot_and_the_mask(cases):
    seen = {n: set() for n in ("r1", "r3", "m1", "m2")}
    for d, _, _, regs in cases.values():
        mask = np.fromfile(d / "c3_valid.u8", "u1") > 0
        for n in RULES | MLPS:
            s, (P, flag, cc, vc) = slot(d, n), np.fromfile(d / f"{n}_result.u32", "<u4").tolist()
            assert (P, cc, vc) == (regs.P, ((s == 3) & mask).sum(), ((s >= 2) & mask).sum())
            assert flag == (2 if vc < regs.V_min else int(65536 * cc > P * vc))
            if n in seen:
                seen[n].add(flag)
    assert all(v == {0, 1, 2} for v in seen.values()), seen

MLP_BUGS = {"input not limited": dict(clip=65535), "input limit one step low": dict(clip=8183),
            "no ReLU": dict(relu=False), "no upper limit": dict(h_max=1 << 20), "upper limit one low": dict(h_max=1022), "y >= 0": dict(zero=True),
            "bias 255": dict(bias=255), "dates swapped": dict(order=(2, 3, 0, 1)), "bands swapped": dict(order=(1, 0, 3, 2)),
            "low input bit lost": dict(drop=4)}

@pytest.mark.parametrize("bug", MLP_BUGS)
@pytest.mark.parametrize("n", ["m1", "m2"])
def test_vectors_catch_mlp_bugs(cases, n, bug):
    _, band, valid, _ = cases["slot_edges"]
    w1, w2, _ = MLPS[n]
    assert ((mlp(w1, w2, band, **MLP_BUGS[bug]) != mlp(w1, w2, band)) & valid).any()

@pytest.mark.parametrize("n,bug", [("mx2", dict(a_bits=WIDTH + 12)), ("mx1", dict(y_bits=WIDTH + 13))])
def test_vectors_catch_an_accumulator_one_bit_short(cases, n, bug):
    _, band, valid, _ = cases["slot_edges"]
    assert ((mlp(*MLPS[n][:2], band, **bug) != mlp(*MLPS[n][:2], band)) & valid).any()

def used(w1, w2):
    """Hidden units that can be above 0 and have an output weight"""
    return (np.maximum(w1[:, :4], 0).sum(1) * 1023 + w1[:, 4] * 256 >= LIM) & (w2[:8] != 0)

def test_unused_hidden_units():
    assert [int(used(*MLPS[n][:2]).sum()) for n in ("m1", "m2", "mx3")] == [6, 7, 8]

@pytest.mark.parametrize("n", ["m1", "m2", "mx3"])
def test_vectors_catch_any_single_wrong_weight(cases, n):
    """In m1 and m2, except those of a hidden unit that is never used"""
    _, band, valid, _ = cases["slot_edges"]
    w1, w2, _ = MLPS[n]
    good, matters = mlp(w1, w2, band), np.append(used(w1, w2).repeat(5), np.append(used(w1, w2), True))
    for k in np.flatnonzero(matters):
        w = np.append(w1.ravel(), w2)
        w[k] += 1 if w[k] < LIM - 1 else -1
        assert ((mlp(w[:40].reshape(8, 5), w[40:], band) != good) & valid).any(), k

@pytest.mark.parametrize("n,bug", [(n, bug) for n in ("r1", "r3") for bug in (
    dict(clamp=False), dict(equal=True), dict(u_bits=31), "T + 1", "T - 1")] + [("rx2", dict(u_bits=32))], ids=str)
def test_vectors_catch_rule_bugs(cases, n, bug):
    """u = d2 * 2^14 + T * s2 needs 32 bits with the fixed T's and 33 with any T"""
    _, band, valid, _ = cases["slot_edges"]
    T = RULES[n][0]
    bad = rule(T, band, **bug) if isinstance(bug, dict) else rule(T + (1 if "+" in bug else -1), band)
    assert ((bad != rule(T, band)) & valid).any()

@pytest.mark.parametrize("name", ["gain", "offset", "l2a_offset"])
def test_vectors_catch_crossed_registers(cases, name):
    """Swapping any two values of a register changes the count of every set that is built."""
    d, _, _, regs = cases["slot_registers"]
    _, dn, scl = vd.read_case(d)
    v = np.array(getattr(regs, name))
    for i in range(v.size):
        for j in range(i):
            w = v.ravel().copy()
            w[[i, j]] = w[[j, i]]
            r = rm.Regs(**{**vars(regs), name: w.reshape(v.shape).tolist()})
            files = ms.expected(RULES, MLPS, WIDTH, rm.run_pipeline(ms.TARGET.cfg, r, dn, scl), r, False)
            for n in ("r1", "r3", "m1", "m2"):
                assert files[f"{n}_result.u32"][0] != np.fromfile(d / f"{n}_result.u32", "<u4").tolist(), (i, j, n)

def test_header_holds_the_constants(cases):
    text = (cases["slot_edges"][0].parent / "slot_sets.h").read_text()
    get = lambda name: [int(v) for v in re.findall(r"-?\d+", re.search(rf" {name}(?:\[\d\])* = (.*);", text)[1])]
    assert get("MLP_WIDTH") == [WIDTH]
    assert all(get(f"{n}_T") == [T] for n, (T, _) in RULES.items())
    assert all(get(f"{n}_w1") == w1.ravel().tolist() and get(f"{n}_w2") == w2.tolist() for n, (w1, w2, _) in MLPS.items())

def test_same_code_gives_the_same_files(cases, tmp_path):
    ms.generate(tmp_path)
    old = json.loads((cases["slot_edges"][0].parents[1] / "MANIFEST.json").read_text())
    assert json.loads((tmp_path / "MANIFEST.json").read_text()) == old
    assert "m1_slot.u8" in old["vectors"]["CfgBurn16/slot_edges"]["sha256"]
