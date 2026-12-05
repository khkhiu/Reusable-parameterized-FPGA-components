"""
Offline tests for scl_check.py and the burn-event support in fetch_tiles.py (fake scenes, no network).
"""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fetch_tiles as ft  # noqa: E402
import scl_check as sc  # noqa: E402
import reference_model as rm  # noqa: E402
from test_fetch_tiles import CRS, X0, Y0, N10, FakeCatalog, _tif  # noqa: E402

N20 = N10 // 2
R0, C0 = 302, 152  # AOI origin on the 10 m grid (even, so it lines up with 20 m)
SCAR = (R0 // 2 + 20, C0 // 2 + 30, 100, 80)  # 20 m: row, col, height, width


def _burn_item(tmp, iid, date, nir10, swir20, scl, offset=-0.1):
    assets = {}
    for key, arr, res in (("nir", nir10, 10), ("swir22", swir20, 20)):
        p = tmp / f"{iid}_{key}.tif"
        _tif(p, arr, res, "uint16")
        assets[key] = {"href": str(p), "raster:bands": [{"scale": 0.0001, "offset": offset}]}
    p = tmp / f"{iid}_scl.tif"
    _tif(p, scl, 20, "uint8")
    assets["scl"] = {"href": str(p)}
    return {"id": iid, "assets": assets,
            "properties": {"datetime": f"{date}T19:00:00Z", "grid:code": "MGRS-10TEK",
                           "s2:processing_baseline": "05.00", "eo:cloud_cover": 1.0}}


@pytest.fixture(scope="module")
def fire(tmp_path_factory):
    """Forest on t1. On t2 a burn scar: its left half labelled cloud shadow, its right half dark
    area. A real cloud sits elsewhere on t2 (cloud also lowers NBR, so it shows up as 'burned')."""
    tmp = tmp_path_factory.mktemp("fire")
    nir1 = np.full((N10, N10), 1000 + 3000)  # NIR 0.30 reflectance
    sw1 = np.full((N20, N20), 1000 + 1000)  # SWIR2 0.10: NBR 0.5
    nir2, sw2 = nir1.copy(), sw1.copy()
    scl1 = np.full((N20, N20), rm.SclClass.VEGETATION)
    scl2 = scl1.copy()
    r, c, h, w = SCAR
    nir2[2 * r:2 * (r + h), 2 * c:2 * (c + w)] = 1000 + 1200  # burned: NIR 0.12, SWIR2 0.20,
    sw2[r:r + h, c:c + w] = 1000 + 2000                       # NBR -0.25, dNBR 0.75
    scl2[r:r + h, c:c + w // 2] = rm.SclClass.CLOUD_SHADOW
    scl2[r:r + h, c + w // 2:c + w] = rm.SclClass.DARK
    cr, cc = R0 // 2 + 200, C0 // 2 + 300  # 40 x 40 cloud
    nir2[2 * cr:2 * (cr + 40), 2 * cc:2 * (cc + 40)] = 1000 + 6000
    sw2[cr:cr + 40, cc:cc + 40] = 1000 + 5000  # NBR 0.09, dNBR 0.41
    scl2[cr:cr + 40, cc:cc + 40] = rm.SclClass.CLOUD_HIGH
    items = [_burn_item(tmp, "S2B_10TEK_20180721_1_L2A", "2018-07-21", nir1, sw1, scl1),
             _burn_item(tmp, "S2B_10TEK_20180909_1_L2A", "2018-09-09", nir2, sw2, scl2)]
    aoi = [X0 + C0 * 10, Y0 - (R0 + 2 * 256) * 10, X0 + (C0 + 3 * 256) * 10, Y0 - R0 * 10]
    scene = {"hazard": "burn", "event_date": "2018-07-23", "event_end": "2018-08-30",
             "aoi": aoi, "aoi_crs": CRS, "search": {"start": "2018-07-01", "end": "2018-09-30"},
             "t1": items[0]["id"], "t2": items[1]["id"]}
    return {"items": items, "scene": scene}


def test_nbr_and_nodata():
    out = sc.nbr(np.array([4000, 0, 1000, 900]), np.array([2000, 2000, 1000, 1000]), 1000, 1000)
    assert out[0] == pytest.approx(0.5)
    assert np.isnan(out[1])  # NIR no-data
    assert np.isnan(out[2])  # both at the offset: sum 0
    assert np.isnan(out[3])  # sum negative after the offset


def test_mean_2x2_keeps_nodata():
    a = np.array([[4, 6, 1, 1], [8, 2, 1, 0]])
    assert sc.mean_2x2(a).tolist() == [[5.0, 0.0]]


def test_breakdown_shares():
    scl = np.stack([np.full((2, 4), rm.SclClass.VEGETATION),
                    np.array([[3, 3, 2, 4], [4, 4, 4, 4]])])
    dnbr = np.array([[0.5, 0.6, 0.3, 0.2], [0.0, 0.05, np.nan, -0.2]])
    res = sc.breakdown(scl, dnbr)
    assert (res["n_valid"], res["n_burned"], res["n_unburned"]) == (7, 3, 3)
    assert res["burned_t2"][rm.SclClass.CLOUD_SHADOW] == pytest.approx(2 / 3)
    assert res["burned_t2"][rm.SclClass.DARK] == pytest.approx(1 / 3)
    assert res["burned_t1"][rm.SclClass.VEGETATION] == pytest.approx(1.0)
    assert res["unburned_t2"][rm.SclClass.VEGETATION] == pytest.approx(1.0)


def test_end_to_end_on_fake_fire(fire, capsys):
    scl, dnbr, info = sc.read_event(fire["scene"], "carr_test", FakeCatalog(fire["items"]))
    assert info["offsets"] == [1000, 1000] and info["size_20m"] == [256, 384]
    res = sc.breakdown(scl, dnbr)
    r, c, h, w = SCAR
    assert res["n_burned"] == h * w + 40 * 40  # scar plus the cloud
    total = res["n_burned"]
    assert res["burned_t2"][rm.SclClass.CLOUD_SHADOW] == pytest.approx(h * w / 2 / total)
    assert res["burned_t2"][rm.SclClass.DARK] == pytest.approx(h * w / 2 / total)
    assert res["burned_t2"][rm.SclClass.CLOUD_HIGH] == pytest.approx(1600 / total)
    text = sc.report(res)
    assert "would mask on t2: 58.3%" in text  # shadow half + cloud: (4000 + 1600) / 9600
    assert "labelled cloud shadow" in text and "labelled dark area" in text
    assert "probably cloud, not burn" in text


def test_offsets_must_agree(fire):
    items = json.loads(json.dumps(fire["items"]))
    items[0]["assets"]["swir22"]["raster:bands"][0]["offset"] = 0.0
    with pytest.raises(ValueError, match="disagree"):
        sc.read_event(fire["scene"], "carr_test", FakeCatalog(items))


def test_search_invalid():
    cfg, d = ft.HAZARDS["landslide"]
    assert ft.search_invalid("landslide") == d(cfg).invalid_classes
    inv = ft.search_invalid("burn")
    for c in (rm.SclClass.CLOUD_SHADOW, rm.SclClass.DARK, rm.SclClass.WATER):
        assert not inv >> c & 1  # the classes in question never decide the dates
    for c in (rm.SclClass.CLOUD_MED, rm.SclClass.CLOUD_HIGH, rm.SclClass.CIRRUS):
        assert inv >> c & 1


def test_pick_waits_for_event_end(fire, tmp_path):
    """A clear image mid-fire must not become t2 when event_end is set."""
    items = list(fire["items"])
    mid = json.loads(json.dumps(items[1]))
    mid["id"], mid["properties"]["datetime"] = "S2B_10TEK_20180810_1_L2A", "2018-08-10T19:00:00Z"
    cat = FakeCatalog(items + [mid])
    t1, t2 = ft.cmd_pick(fire["scene"], "carr_test", cat)
    assert (t1, t2) == (items[0]["id"], items[1]["id"])
    no_end = {k: v for k, v in fire["scene"].items() if k != "event_end"}
    assert ft.cmd_pick(no_end, "carr_test", cat)[1] == mid["id"]


def test_fetch_skips_burn(fire, tmp_path, capsys):
    scenes = tmp_path / "scenes.json"
    scenes.write_text(json.dumps({"carr_test": fire["scene"]}))
    assert ft.main(["fetch", "--scenes", str(scenes), "--out", str(tmp_path)]) == 0
    assert "skipped, no pipeline config" in capsys.readouterr().out
    assert not (tmp_path / "carr_test").exists()


def test_unreadable_items_are_skipped(fire, capsys):
    """Older catalogue items can point to requester-pays JP2 files GDAL can't open:
    search reports them and pick still chooses from the readable ones."""
    bad = json.loads(json.dumps(fire["items"][0]))
    bad["id"], bad["properties"]["datetime"] = "S2B_10TEK_20180710_0_L2A", "2018-07-10T19:00:00Z"
    for a in bad["assets"].values():
        a["href"] = "/nonexistent/sentinel-s2-l2a/tiles/10/T/EK/2018/6/24/0/R10m/B08.jp2"
    cat = FakeCatalog([bad] + fire["items"])
    rows = ft.cmd_search(fire["scene"], "carr_test", cat)
    assert rows[0]["readable"] is False and rows[0]["valid"] is None
    out = capsys.readouterr().out
    assert "not readable" in out and "1 item(s) not readable" in out
    assert ft.cmd_pick(fire["scene"], "carr_test", cat) == (fire["items"][0]["id"], fire["items"][1]["id"])
    with pytest.raises(SystemExit, match="could not be opened"):
        ft.cmd_pick(fire["scene"], "carr_test", FakeCatalog([bad]))