"""Tests for cabuar_index.py (made-up scenes in CaBuAr's layout, no download)."""

import sys
from pathlib import Path

import h5py
import hdf5plugin
import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cabuar_index as ci  # noqa: E402
import reference_model as rm  # noqa: E402

N = 6 * 256 + 90  # 6 x 6 tiles and a remainder, as in the real scenes
FIRE = (300, 420, 40, 200)  # rows, columns: inside tile (1, 0)


def image(seed, offset=0):
    """Band k has values around 300 + 100 k, so a wrong band shows."""
    noise = np.random.default_rng(seed).integers(0, 60, (N, N, 12))
    return (noise + 300 + 100 * np.arange(12) + offset).astype(np.uint16)


def product(tile="10SGJ", offset=0):
    return f"S2A_MSIL2A_20180401T184921_N0{4 if offset else 2}00_R113_T{tile}_20180401T234007"


def cut(path, scenes, free=100, pack={}, fires=(FIRE,), fold="", names={}, bands_first=True):
    """scenes: {uid: (pre or None, post, comments)}. Returns scenes.csv by uid, and tiles.csv.
    Default layout as in the real full scenes: uid / {pre_fire, post_fire} (12, rows, cols), mask (1, rows, cols)."""
    mask = np.zeros((N, N), np.uint8)
    for a, b, c, d in fires:
        mask[a:b, c:d] = 1
    with h5py.File(path / "a.hdf5", "w") as f:
        for uid, (pre, post, codes) in scenes.items():
            for name, a in (("pre_fire", pre), ("post_fire", post), ("mask", mask[..., None])):
                if a is not None:
                    a = np.moveaxis(a, -1, 0) if bands_first else a
                    chunks = (1, 172, 344) if bands_first else (200, 200, a.shape[2])
                    f.create_dataset(f"{fold}{uid}/{name}", data=a, chunks=chunks, **pack)
            f[f"{fold}{uid}/post_fire"].attrs["comments"] = codes
    names = {(u, post): product() for u in scenes for post in (False, True)} | names
    ci.cut([path / "a.hdf5"], path, free, names)
    return ci.load(path / "scenes.csv").set_index("uid"), ci.load(path / "tiles.csv")


def free_tiles(t):
    return set(t[t.fire_free == 1][["row", "col"]].itertuples(index=False, name=None))


def test_tile_has_the_right_bands_ground_fraction_and_offsets(tmp_path):
    pre, post = image(1), image(2, 1000)
    post[310:320, 50:60, 7] = 0  # no-data inside the fire: 100 pixels
    _, t = cut(tmp_path, {"aa": (pre, post, "")}, pack=hdf5plugin.BZip2(), names={("aa", True): product(offset=1000)})
    t = t[t.fire_free == 0]
    assert t.file.tolist() == ["aa_r1_c0.npz"]
    assert t.burned_frac.item() == pytest.approx((120 * 160 - 100) / (256 ** 2 - 100), abs=1e-6)
    z = np.load(tmp_path / "aa_r1_c0.npz")
    for band, k in (("B08", 7), ("B12", 11)):
        assert np.array_equal(z[band], np.stack([pre[256:512, :256, k], post[256:512, :256, k]]))
    assert z["mask"].sum() == 120 * 160 and z["l2a_offset"].tolist() == [0, 1000]


def test_fire_free_tiles_keep_their_distance(tmp_path):
    fires = [FIRE, (1100, 1180, 1040, 1100)]  # tiles (1, 0) and (4, 4)
    _, t = cut(tmp_path, {"aa": (image(1), image(2), "")}, fires=fires)

    def gap(lo, hi, k):  # pixels between tile k and lo..hi - 1 on one axis
        return max(lo - (k + 1) * 256, k * 256 - hi, -1) + 1
    want = {(r, c) for r in range(6) for c in range(6)
            if all(max(gap(a, b, r), gap(x, y, c)) > 100 for a, b, x, y in fires)}
    assert free_tiles(t) == want and not want & {(4, 3), (3, 4), (0, 0), (1, 1)}


def test_fire_free_tiles_reject_no_data_cloud_and_shared_ground(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "OWN", 5 * 256)
    pre, post = image(1), image(2, 1000)
    pre[768, 768, 11] = 0               # one no-data pixel in tile (3, 3)
    post[1024:1064, 1024:1064, 1] = 3100  # cloud in (4, 4): 2.4%, above 2000 + offset
    post[1024:1064, 768:808, 1] = 2900    # (4, 3): not bright once the offset is off
    s, t = cut(tmp_path, {"aa": (pre, post, "")}, names={("aa", True): product(offset=1000)})
    assert not free_tiles(t) & {(3, 3), (4, 4)} and (4, 3) in free_tiles(t)
    assert t[t.fire_free == 1][["row", "col"]].max().max() == 4
    assert (s.free_nodata.item(), s.free_bright.item()) == (1, 1)


def test_unusable_scenes_are_listed_but_not_cut(tmp_path):
    a, b = image(1), image(2)
    s, t = cut(tmp_path, {"none": (None, b, ""), "cloud": (a, b, "3-6"), "wrong": (a, b, "4"),
                          "hazy": (a, image(2, 1000), ""), "shadow": (a, b, ""), "missing": (a, b, ""), "moved": (a, b, ""), "small": (a, b, "2-10")},
               fold="0/", bands_first=False, names={("shadow", True): product(offset=1000), ("missing", False): "",
                               ("moved", False): product("11SKU")})  # and the layout the dataset card describes
    assert s.status.to_dict() == {"none": "no pre-fire image", "cloud": "cloud over the burned area",
                                  "wrong": "mask wrong", "hazy": "too bright for no L2A offset (haze over the scene?)",
                                  "shadow": "used",
                                  "missing": "dates not on one tile in the metadata",
                                  "moved": "dates not on one tile in the metadata", "small": "used"}
    assert set(t.uid) == {"small", "shadow"}
    # Their fires still count against fire-free tiles, unless the mask itself is wrong.
    assert s.burned_cells["none"] == s.burned_cells["cloud"] == "1_0" and s.burned_cells["wrong"] == ""


def test_stopping_and_order_make_no_difference(tmp_path, monkeypatch):
    data = {"aa": (image(1), image(2), ""), "bb": (image(3), image(4), "")}
    (tmp_path / "again").mkdir()
    _, whole = cut(tmp_path, data, free=4)
    real, calls = ci.cut_scene, []

    def stops(*a):
        calls.append(a[0])
        if len(calls) == 2:
            raise KeyboardInterrupt
        return real(*a)
    monkeypatch.setattr(ci, "cut_scene", stops)
    monkeypatch.setattr(ci, "scenes", lambda f: [(u, f[u]) for u in ("bb", "aa")])
    with pytest.raises(KeyboardInterrupt):
        cut(tmp_path / "again", data, free=4)
    _, again = cut(tmp_path / "again", data, free=4)
    assert calls == ["bb", "aa", "aa"] and again.equals(whole) and len(whole) == 2 * (1 + 4)


def test_patches_give_burned_tiles_and_comments(tmp_path, capsys):
    """The patch file's layout: uuid_n / {pre_fire, post_fire} (512, 512, 12), mask (512, 512, 1); comments on the patch."""
    pre, post = image(1)[:512, :512], image(2)[:512, :512]
    fire = np.zeros((512, 512, 1), np.uint8)
    fire[20:120, 300:400] = 1  # tile (0, 1) only
    with h5py.File(tmp_path / "512x512.hdf5", "w") as f:
        for name, codes, has_pre in (("aa_0", [2, 11], True), ("aa_1", [2], False), ("bb_0", [6], True), ("cc_0", [4], True)):
            f[f"{name}/post_fire"], f[f"{name}/mask"] = post, fire
            if has_pre:
                f[f"{name}/pre_fire"] = pre
            f[name].attrs["comments"], f[name].attrs["fold"] = np.array(codes), 1
    names = {(u, post): product() for u in ("aa", "bb", "cc") for post in (False, True)}
    out = tmp_path / "out"
    ci.cut([tmp_path / "512x512.hdf5"], out, 10, names)
    notes = ci.patch_comments(tmp_path / "512x512.hdf5")
    assert notes == {"aa": [2, 11], "bb": [6], "cc": [4]}
    cut(tmp_path, {"cc": (image(3), image(4), "")}, names=names)  # a full scene with no comments of its own
    ci.cut([tmp_path / "a.hdf5"], out, 10, names, notes)
    s, t = ci.load(out / "scenes.csv").set_index("uid"), ci.load(out / "tiles.csv")
    assert s.status.to_dict() == {"aa_0": "used", "aa_1": "no pre-fire image", "bb_0": "cloud over the burned area",
                                  "cc": "mask wrong", "cc_0": "mask wrong"}
    assert t.file.tolist() == ["aa_0_r0_c1.npz"] and (t.scene.item(), t.source.item(), t.fire_free.item()) == ("aa", "patch", 0)
    assert s.burned_cells["aa_0"] == "" and s.comments["aa_0"] == "2-11"
    z = np.load(out / "aa_0_r0_c1.npz")
    assert np.array_equal(z["B12"], np.stack([pre[:256, 256:, 11], post[:256, 256:, 11]]))
    ci.inspect(tmp_path / "512x512.hdf5")
    assert "4 patches of 3 scenes, 3 with pre_fire, 4 with comments" in capsys.readouterr().out


# grouping
def tiles(rows):
    """rows: (uid, row, col, fire_free, bright_t2), all from full scenes"""
    t = pd.DataFrame(rows, columns=["uid", "row", "col", "fire_free", "bright_t2"])
    return t.assign(bright_t1=0.0, scene=t.uid, source="full")


def scene_rows(**cols):
    return pd.DataFrame(cols).assign(scene=lambda x: x.uid, source="full")


def test_same_ground_goes_to_one_fold():
    s = scene_rows(uid=[f"u{i}" for i in range(40)], burned_cells="",
                   post_product=[product(f"10SG{'ABCDEFGHJKLMN'[i % 13]}") for i in range(40)])
    t = ci.group(s, tiles([(u, r, 0, 0, 0.0) for i, u in enumerate(s.uid) for r in range(1 + i % 5)]))
    assert len(t) == 120 and t.place.nunique() == 13 and (t.groupby("place").fold.nunique() == 1).all()
    sizes = t.fold.value_counts()
    assert len(sizes) == 5 and sizes.max() - sizes.min() <= 8


def test_cloudy_tiles_and_ground_that_burned_in_another_scene_are_dropped():
    s = scene_rows(uid=["a", "b", "c"], burned_cells=["1_1", "2_2 3_3", "4_4"],
                   post_product=[product("10SGJ"), product("10SGJ"), product("11SKU")])
    t = tiles([("a", 1, 1, 0, 0.0), ("a", 2, 2, 1, 0.0), ("a", 4, 4, 1, 0.0), ("a", 5, 5, 1, 0.0), ("b", 2, 2, 0, 0.5)])
    kept = ci.group(s, t)
    assert (kept.uid + kept.row.astype(str)).tolist() == ["a1", "a4", "a5"]


def test_full_scene_wins_over_its_patches():
    s = pd.concat([scene_rows(uid=["a"], burned_cells="", post_product=[product()]),
                   pd.DataFrame({"uid": ["a_0", "d_0"], "scene": ["a", "d"], "source": "patch", "burned_cells": "",
                                 "post_product": product()})])
    t = pd.concat([tiles([("a", 1, 1, 0, 0.0)]), tiles([("a_0", 0, 0, 0, 0.0), ("d_0", 0, 0, 0, 0.0)])
                   .assign(scene=["a", "d"], source="patch")])
    assert ci.group(s, t).uid.tolist() == ["a", "d_0"]


def test_products_from_the_metadata(tmp_path):
    rows = [("a", True, "A1")] * 121 + [("a", False, "A0")] * 121 + [("b", True, "B1"), ("b", True, "B2"), ("b", False, "B0")]
    pd.DataFrame(rows, columns=["uuid", "post", "name"]).to_parquet(tmp_path / "m.parquet")
    assert ci.products(tmp_path / "m.parquet") == {("a", True): "A1", ("a", False): "A0", ("b", False): "B0"}


def test_whole_run_and_the_reference_model(tmp_path, monkeypatch, capsys):
    cut(tmp_path, {f"u{i}": (image(i), image(9 + i, 1000 * (i == 2)), "") for i in range(4)}, free=5)
    for f in tmp_path.glob("*.[cn][sp][vz]"):
        f.unlink()  # only a.hdf5 is wanted from the helper: main does the cutting here
    meta = tmp_path / "metadata.parquet"
    pd.DataFrame([(f"u{i}", post, product(f"10SG{c}", 1000 * (post and i == 2)), [1.0, 2.0])
                  for i, c in enumerate("JJKL") for post in (True, False) for _ in range(3)],
                 columns=["uuid", "post", "name", "x"]).to_parquet(meta)
    files = [str(tmp_path / "a.hdf5"), "--out", str(tmp_path), "--meta", str(meta), "--free", "5"]
    ci.main(["inspect", str(tmp_path / "a.hdf5"), str(meta)])
    ci.main(["cut", *files])
    ci.main(["group", *files[1:]])
    out = capsys.readouterr().out
    assert "24 of 24 tiles kept" in out and "4 full scenes of 4 scenes, 4 with pre_fire" in out
    idx = ci.load(tmp_path / "index.csv")
    fold = dict(zip(idx.uid, idx.fold))
    assert fold["u0"] == fold["u1"] and len(set(fold.values())) == 3
    # The tiles work as real crops once the model knows the burn route: every pixel gets through C3.
    monkeypatch.setitem(rm.ROUTES, "burn", (8, 12))
    monkeypatch.setitem(rm.DEFAULTS, "burn", rm.landslide_defaults)
    dn, scl, regs = rm.crop_inputs(np.load(tmp_path / "u2_r1_c0.npz"), rm.CfgLandslide16, "burn")
    res = rm.run_pipeline(rm.CfgLandslide16, regs, dn, scl)
    assert res["tile"].valid_count == 65536
    assert np.median(res["band"][1, 0]) == pytest.approx(1030, abs=3)  # B08 with the offset off
