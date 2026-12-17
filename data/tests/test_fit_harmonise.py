"""Tests for fit_harmonise.py (made-up crops, no network)."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fit_harmonise as fh  # noqa: E402
import reference_model as rm  # noqa: E402

LINE = {8: (0.94, 60.0), 4: (1.08, -25.0)}  # band: t1 = a * t2 + b


def _crop(path, seed, changed=0.1):
    """t2 random, t1 on LINE plus noise; a share of t1 pixels is unrelated (real change)."""
    rng = np.random.default_rng(seed)
    bands = {}
    for b, (lo, hi) in ((3, (300, 1500)), (4, (200, 1800)), (8, (800, 5000))):
        a, c = LINE.get(b, (1.0, 0.0))
        t2 = rng.uniform(lo, hi, (256, 256))
        t1 = a * t2 + c + rng.normal(0, 10, t2.shape)
        hit = rng.random(t2.shape) < changed
        t1[hit] = rng.uniform(lo, hi, hit.sum())
        bands[f"B{b:02d}"] = (np.stack([t1, t2]) + 1000).round().astype(np.uint16)
    scl = np.full((2, 128, 128), 4, np.uint8)
    scl[0, :20] = 9  # cloud over garbage, which the mask must remove
    bands["B08"][0, :40], bands["B04"][0, :40] = 9000, 9000
    np.savez(path, SCL=scl, l2a_offset=np.array([1000, 1000]), **bands)
    return path


def test_recovers_the_line_despite_change_and_cloud(tmp_path):
    _, _, rows = fh.fit([_crop(tmp_path / f"c{i}.npz", i) for i in range(2)])
    for band, a, b, kept, _, after in rows:
        want_a, want_b = LINE[int(band[1:])]
        assert a == pytest.approx(want_a, abs=0.01) and b == pytest.approx(want_b, abs=20)
        assert 0.8 < kept < 1.0 and abs(after) < 5


def test_split_maps_both_dates_to_the_same_level():
    for a, b in LINE.values():
        (g1, o1), (g2, o2) = fh.split(a, b)
        x2 = np.linspace(200, 5000, 50)
        t1, t2 = ((a * x2 + b) * g1 / 16384 + o1), (x2 * g2 / 16384 + o2)
        assert np.abs(t1 - t2).max() < 1.5
        assert (g1, o1) != (16384, 0) and (g2, o2) != (16384, 0)


def test_unrelated_dates_are_rejected():
    rng = np.random.default_rng(3)
    with pytest.raises(ValueError):
        fh.fit_line(rng.uniform(0, 5000, 10000), rng.uniform(0, 5000, 10000))


def test_written_file_holds_raw_registers(tmp_path, monkeypatch):
    out = tmp_path / "fixed_regs.json"
    monkeypatch.setattr(fh, "JSON", out)
    (tmp_path / "crops" / "ev").mkdir(parents=True)
    _crop(tmp_path / "crops" / "ev" / "a.npz", 5)
    monkeypatch.setattr(fh, "HERE", tmp_path)
    fh.main(["ev", "--crops", str(tmp_path / "crops"), "--write"])
    j = json.loads(out.read_text())
    r = rm.landslide_defaults(rm.CfgLandslide16)
    r.gain, r.offset = j["gain"], j["offset"]
    r.check(rm.CfgLandslide16)
    assert "ev" in j["source"]
