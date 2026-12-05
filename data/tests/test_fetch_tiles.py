
"""
Offline tests with fake GeoTIFF scenes and a fake STAC catalogue.
"""

import csv
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fetch_tiles as ft  # noqa: E402
import reference_model as rm  # noqa: E402

CRS = "EPSG:32632"
X0, Y0 = 300000.0, 6820020.0  # scene upper-left corner
N10 = 1600  # 16 km scene on the 10 m grid


def _tif(path, arr, res, dtype, x0=X0):
    with rasterio.open(path, "w", driver="GTiff", width=arr.shape[1], height=arr.shape[0], count=1,
                       dtype=dtype, crs=CRS, transform=from_origin(x0, Y0, res, res), nodata=0) as ds:
        ds.write(arr.astype(dtype), 1)


def _item(tmp, iid, date, arrays, scl, offset, pb="05.00", grid="MGRS-32VLP", x0=X0):
    assets = {}
    for band, key in ft.ASSET.items():
        p = tmp / f"{iid}_{key}.tif"
        _tif(p, arrays[band], 10, "uint16", x0)
        assets[key] = {"href": str(p), "raster:bands": [{"scale": 0.0001, "offset": offset}]}
    p = tmp / f"{iid}_scl.tif"
    _tif(p, scl, 20, "uint8", x0)
    assets["scl"] = {"href": str(p)}
    return {"id": iid, "assets": assets,
            "properties": {"datetime": f"{date}T11:00:00Z", "grid:code": grid,
                           "s2:processing_baseline": pb, "eo:cloud_cover": 1.0}}


class FakeCatalog:
    def __init__(self, items):
        self.items = {i["id"]: i for i in items}

    def search(self, bbox, start, end):
        return [i for i in self.items.values() if start <= ft.item_date(i) <= end]

    def get(self, iid):
        return self.items[iid]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Forest scene; on T2 a bare 40x40-pixel scar sits in one tile and a cloud covers another."""
    tmp = tmp_path_factory.mktemp("scenes")
    rng = np.random.default_rng(0)
    base = {3: 1700, 4: 1300, 8: 5000}  # DN including the 1000 offset: NDVI ~ 0.6
    t1 = {b: v + rng.integers(-40, 41, (N10, N10)) for b, v in base.items()}
    t2 = {b: v + rng.integers(-40, 41, (N10, N10)) for b, v in base.items()}
    # AOI: 3 x 4 tiles starting at pixel (row 301, col 151) -> snapped to (302, 152)
    r0, c0 = 302, 152
    sr, sc = r0 + 256 + 100, c0 + 2 * 256 + 60  # scar inside tile (1, 2)
    for b, v in {3: 1900, 4: 3200, 8: 3500}.items():
        t2[b][sr:sr + 40, sc:sc + 40] = v
    scl1 = np.full((N10 // 2, N10 // 2), rm.SclClass.VEGETATION)
    scl2 = scl1.copy()
    scl2[r0 // 2:(r0 + 256) // 2, (c0 + 3 * 256) // 2:(c0 + 4 * 256) // 2] = rm.SclClass.CLOUD_HIGH  # tile (0, 3)
    items = [_item(tmp, "S2A_32VLP_20190728_1_L2A", "2019-07-28", t1, scl1, -0.1),
             _item(tmp, "S2A_32VLP_20190827_1_L2A", "2019-08-27", t2, scl2, -0.1)]
    minx, maxy = X0 + 151 * 10 - 5, Y0 - 301 * 10 + 5  # deliberately off the 20 m grid
    maxx, miny = X0 + (152 + 4 * 256) * 10 + 15, Y0 - (302 + 3 * 256) * 10 - 15
    scene = {"hazard": "landslide", "event_date": "2019-07-30",
             "aoi": [minx, miny, maxx, maxy], "aoi_crs": CRS,
             "search": {"start": "2019-07-01", "end": "2019-08-31"},
             "t1": items[0]["id"], "t2": items[1]["id"]}
    return {"tmp": tmp, "items": items, "scene": scene, "t1": t1, "t2": t2, "scl2": scl2,
            "scar": (sr, sc)}


def test_l2a_offset_from_asset_metadata(world):
    it = json.loads(json.dumps(world["items"][0]))
    assert ft.l2a_offset(it) == 1000
    for a in ft.ASSET.values():
        it["assets"][a]["raster:bands"][0]["offset"] = 0.0
    it["properties"]["s2:processing_baseline"] = "02.13"
    assert ft.l2a_offset(it) == 0
    it["properties"]["s2:processing_baseline"] = "05.00"
    with pytest.warns(UserWarning):
        ft.l2a_offset(it)  # offset 0 at baseline 5: suspicious, warn
    it["assets"]["red"]["raster:bands"][0]["offset"] = -0.1
    with pytest.raises(ValueError):
        ft.l2a_offset(it)  # bands disagree


def test_check_pair(world):
    a, b = world["items"]
    ft.check_pair(a, b)
    with pytest.raises(ValueError):
        ft.check_pair(b, a)  # wrong order
    c = json.loads(json.dumps(b))
    c["properties"]["grid:code"] = "MGRS-32VLQ"
    with pytest.raises(ValueError):
        ft.check_pair(a, c)
    c = json.loads(json.dumps(b))
    c["properties"]["s2:processing_baseline"] = "02.13"
    with pytest.warns(UserWarning):
        ft.check_pair(a, c)


def test_grid_snaps_to_20m(world):
    it = world["items"][0]
    with rasterio.open(it["assets"]["nir"]["href"]) as d10, rasterio.open(it["assets"]["scl"]["href"]) as d20:
        c0, r0, nr, nc = ft.grid_for(d10, d20, *ft.aoi_of(world["scene"]))
    assert (c0, r0, nr, nc) == (152, 302, 3, 4)
    assert c0 % 2 == 0 and r0 % 2 == 0


def test_fetch_writes_aligned_crops(world, tmp_path):
    cat = FakeCatalog(world["items"])
    files = ft.cmd_fetch(world["scene"], "jolster_test", cat, tmp_path)
    assert len(files) == 12
    z = np.load(tmp_path / "jolster_test" / "jolster_test_r1_c2.npz")
    assert z["B08"].shape == (2, 256, 256) and z["B08"].dtype == np.uint16
    assert z["SCL"].shape == (2, 128, 128) and z["SCL"].dtype == np.uint8
    assert z["l2a_offset"].tolist() == [1000, 1000]
    meta = json.loads(str(z["meta"]))
    r, c = meta["pixel_row"], meta["pixel_col"]
    assert (r, c) == (302 + 256, 152 + 512)
    assert meta["ul_xy"] == [X0 + c * 10, Y0 - r * 10]
    for b in (3, 4, 8):
        assert np.array_equal(z[f"B{b:02d}"][1], world["t2"][b][r:r + 256, c:c + 256])
    assert np.array_equal(z["SCL"][1], world["scl2"][r // 2:r // 2 + 128, c // 2:c // 2 + 128])


def test_first_look_flags(world, tmp_path):
    cat = FakeCatalog(world["items"])
    ft.cmd_fetch(world["scene"], "jolster_test", cat, tmp_path)
    rows = {(int(r["row"]), int(r["col"])): r
            for r in csv.DictReader(open(tmp_path / "jolster_test" / "index.csv"))}
    assert rows[(1, 2)]["flag"] == "CHANGE" and int(rows[(1, 2)]["change_count"]) == 1600
    assert rows[(0, 3)]["flag"] == "INSUFFICIENT" and float(rows[(0, 3)]["valid_t2"]) == 0
    others = [v["flag"] for k, v in rows.items() if k not in ((1, 2), (0, 3))]
    assert others == ["NO_CHANGE"] * 10


def test_crops_feed_make_vectors(world, tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "model"))
    import make_vectors as mv
    ft.cmd_fetch(world["scene"], "jolster_test", FakeCatalog(world["items"]), tmp_path)
    out = tmp_path / "vec"
    mv.generate(out, ["CfgLandslide16", "CfgFlood16"], [],
                real=[tmp_path / "jolster_test" / "jolster_test_r1_c2.npz"], quiet=True)
    meta = json.loads((out / "CfgLandslide16" / "real_jolster_test_r1_c2" / "meta.json").read_text())
    assert meta["expected"] == {"flag": "CHANGE", "change_count": 1600, "valid_count": 65536}
    assert not (out / "CfgFlood16").exists()  # landslide crop, flood config: skipped


def test_search_reports_aoi_validity(world, capsys):
    rows = ft.cmd_search(world["scene"], "jolster_test", FakeCatalog(world["items"]))
    assert [r["item"]["id"] for r in rows] == [i["id"] for i in world["items"]]
    assert rows[0]["valid"] == 1.0 and rows[0]["inside"]
    assert 0.9 < rows[1]["valid"] < 1.0  # one cloudy tile out of 12 in the AOI
    assert "first image after the event" in capsys.readouterr().out


def test_lonlat_aoi_covers_the_utm_box(world):
    """The real scenes give lon/lat boxes, which grow when reprojected: never fewer tiles."""
    from rasterio.warp import transform_bounds
    sc = world["scene"]
    lonlat = transform_bounds(CRS, "EPSG:4326", *sc["aoi"], densify_pts=21)
    it = world["items"][0]
    with rasterio.open(it["assets"]["nir"]["href"]) as d10, rasterio.open(it["assets"]["scl"]["href"]) as d20:
        c0, r0, nr, nc = ft.grid_for(d10, d20, lonlat)
    assert nr >= 3 and nc >= 4  # the reprojected box only grows, so never fewer tiles
    assert c0 <= 152 and r0 <= 302 and c0 % 2 == 0 and r0 % 2 == 0


def test_aoi_past_scene_edge_fails_loudly(world):
    it = world["items"][0]
    sc = dict(world["scene"])
    minx, miny, maxx, maxy = sc["aoi"]
    with rasterio.open(it["assets"]["nir"]["href"]) as d10, rasterio.open(it["assets"]["scl"]["href"]) as d20:
        with pytest.raises(ft.AoiOutsideScene, match="east by 2000 m"):
            ft.grid_for(d10, d20, [minx, miny, X0 + N10 * 10 + 2000, maxy], CRS)
        with pytest.raises(ft.AoiOutsideScene, match="west"):
            ft.grid_for(d10, d20, [X0 - 50, miny, maxx, maxy], CRS)


@pytest.fixture(scope="module")
def season(world, tmp_path_factory):
    """A month of candidates around a 2019-07-30 event, built to test every pick rule."""
    tmp = tmp_path_factory.mktemp("season")
    t1, t2 = world["t1"], world["t2"]
    clear = np.full((N10 // 2, N10 // 2), rm.SclClass.VEGETATION)
    cloudy = np.full_like(clear, rm.SclClass.CLOUD_MED)
    spec = [  # id, date, scl, baseline, offset, origin
        ("S2A_32VLP_20190720_1_L2A", "2019-07-20", clear, "05.00", -0.1, X0),   # good, but not the latest
        ("S2B_32VLP_20190725_1_L2A", "2019-07-25", clear, "05.00", -0.1, X0),   # expected t1
        ("S2A_32VLP_20190728_1_L2A", "2019-07-28", cloudy, "05.00", -0.1, X0),  # closer, but cloudy
        ("S2A_32VLP_20190729_0_L2A", "2019-07-29", clear, "02.13", 0.0, X0),    # closer, other version
        ("S2B_32VLP_20190730_1_L2A", "2019-07-30", clear, "05.00", -0.1, X0),   # event day: excluded
        ("S2B_32VLP_20190731_0_L2A", "2019-07-31", clear, "02.13", 0.0, X0),    # closer, other version
        ("S2A_32VLQ_20190801_1_L2A", "2019-08-01", clear, "05.00", -0.1, X0 + 10000),  # AOI not inside
        ("S2B_32VLP_20190802_1_L2A", "2019-08-02", cloudy, "05.00", -0.1, X0),  # closer, but cloudy
        ("S2A_32VLP_20190807_1_L2A", "2019-08-07", clear, "05.00", -0.1, X0),   # expected t2
        ("S2B_32VLP_20190812_1_L2A", "2019-08-12", clear, "05.00", -0.1, X0),   # good, but not the earliest
    ]
    items = []
    for iid, date, scl, pb, off, x0 in spec:
        grid = "MGRS-" + iid.split("_")[1]
        items.append(_item(tmp, iid, date, t1 if date < "2019-07-30" else t2, scl, off, pb, grid, x0))
    return FakeCatalog(items)


def test_pick_rules(world, season):
    rows = ft.assess(world["scene"], season)
    inside = {r["item"]["id"]: r["inside"] for r in rows}
    assert inside["S2A_32VLQ_20190801_1_L2A"] is False
    t1, t2, gap, grid, base = ft.choose_pair(rows, "2019-07-30")
    assert (t1["item"]["id"], t2["item"]["id"]) == ("S2B_32VLP_20190725_1_L2A", "S2A_32VLP_20190807_1_L2A")
    assert (gap, grid, base) == (13, "MGRS-32VLP", "05.00")


def test_pick_reports_near_misses(world, season):
    rows = [r for r in ft.assess(world["scene"], season) if r["item"]["properties"]["datetime"] < "2019-08-03"]
    rows = [r for r in rows if "_0_" not in r["item"]["id"]]  # only cloudy images after the event
    with pytest.raises(ValueError, match="clearest after the event is S2B_32VLP_20190802_1_L2A at 0.0%"):
        ft.choose_pair(rows, "2019-07-30")


def test_pick_write_pins_scenes_json(world, season, tmp_path):
    path = tmp_path / "scenes.json"
    sc = {k: v for k, v in world["scene"].items() if k not in ("t1", "t2")}
    path.write_text(json.dumps({"new_event": sc, "other": {"hazard": "flood", "note": "Jølster"}}))
    with pytest.raises(SystemExit, match="pick new_event --write"):
        ft.cmd_fetch(sc, "new_event", season, tmp_path)
    ft.cmd_pick(sc, "new_event", season, scenes_path=path)
    saved = json.loads(path.read_text())
    assert (saved["new_event"]["t1"], saved["new_event"]["t2"]) == \
        ("S2B_32VLP_20190725_1_L2A", "S2A_32VLP_20190807_1_L2A")
    assert "13 days" in saved["new_event"]["choice_note"]
    assert saved["other"] == {"hazard": "flood", "note": "Jølster"}  # other events untouched
    assert "Jølster" in path.read_text()  # non-ASCII kept readable


def test_pick_failure_is_a_clean_message_naming_the_window(world, season):
    sc = dict(world["scene"], search={"start": "2019-07-30", "end": "2019-08-03"})  # nothing before
    with pytest.raises(SystemExit) as e:
        ft.cmd_pick(sc, "narrow", season)
    msg = str(e.value)
    assert "no pair reaches 90%" in msg and "2019-07-30 to 2019-08-03" in msg
    assert "Traceback" not in msg
