"""Tests for cabuar_index.py (made-up scenes in the real files' layouts, no download)."""

import sys
from pathlib import Path
import h5py, hdf5plugin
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
    noise = np.random.default_rng(seed).integers(0, 60, (12, N, N))
    return (noise + 300 + 100 * np.arange(12)[:, None, None] + offset).astype(np.uint16)

def product(tile="10SGJ", baseline="0200"):
    return f"S2A_MSIL2A_20180401T184921_N{baseline}_R113_T{tile}_20180401T234007"

NEW = product(baseline="0400")  # has the L2A offset

@pytest.fixture
def cut(tmp_path, monkeypatch):
    """cut({uid: (pre or None, post)}) -> scenes.csv by uid, tiles.csv. Every date is product() unless in names."""
    def run(scenes, n_free=100, fires=(FIRE,), names={}, notes={}):
        with h5py.File(tmp_path / "a.hdf5", "w") as f:
            for uid, (pre, post) in scenes.items():
                mask = np.zeros((1, N, N), np.uint8)
                for a, b, c, d in fires:
                    mask[0, a:b, c:d] = 1
                for name, a in (("pre_fire", pre), ("post_fire", post), ("mask", mask)):
                    if a is not None:
                        f.create_dataset(f"{uid}/{name}", data=a, chunks=(1, 172, 344))
        monkeypatch.setattr(ci, "products", lambda: {(u, p): product() for u in scenes for p in (False, True)} | names)
        monkeypatch.setattr(ci, "patch_comments", lambda: notes)
        ci.cut([tmp_path / "a.hdf5"], tmp_path, n_free)
        return ci.load(tmp_path / "scenes.csv").set_index("uid"), ci.load(tmp_path / "tiles.csv")
    return run

def free_tiles(t):
    return set(t[t.fire_free == 1][["row", "col"]].itertuples(index=False, name=None))

def test_tile_has_the_right_bands_ground_fraction_and_offsets(cut, tmp_path):
    pre, post = image(1), image(2, 1000)
    post[7, 310:320, 50:60] = 0  # no-data inside the fire: 100 pixels
    _, t = cut({"aa": (pre, post)}, names={("aa", True): NEW})
    t = t[t.fire_free == 0]
    assert t.file.tolist() == ["aa_r1_c0.npz"]
    assert t.burned_frac.item() == pytest.approx((120 * 160 - 100) / (256 ** 2 - 100), abs=1e-6)
    z = np.load(tmp_path / "aa_r1_c0.npz")
    for band, k in (("B08", 7), ("B12", 11)):
        assert np.array_equal(z[band], np.stack([pre[k, 256:512, :256], post[k, 256:512, :256]]))
    assert z["mask"].sum() == 120 * 160 and z["l2a_offset"].tolist() == [0, 1000]

def test_fire_free_tiles_keep_their_distance(cut):
    fires = [FIRE, (1100, 1180, 1040, 1100)]  # tiles (1, 0) and (4, 4)
    _, t = cut({"aa": (image(1), image(2))}, fires=fires)
    gap = lambda lo, hi, k: max(lo - (k + 1) * 256, k * 256 - hi, -1) + 1  # pixels between tile k and lo..hi - 1
    want = {(r, c) for r in range(6) for c in range(6)
            if all(max(gap(a, b, r), gap(x, y, c)) > 100 for a, b, x, y in fires)}
    assert free_tiles(t) == want and not want & {(4, 3), (3, 4), (0, 0), (1, 1)}

def test_fire_free_tiles_reject_no_data_cloud_and_shared_ground(cut, monkeypatch):
    monkeypatch.setattr(ci, "OWN", 5 * 256)
    pre, post = image(1), image(2, 1000)
    pre[11, 768, 768] = 0  # one no-data pixel in tile (3, 3)
    post[1, 1024:1064, 1024:1064] = 3100  # cloud in (4, 4): 2.4%, above 2000 + offset
    post[1, 1024:1064, 768:808] = 2900  # (4, 3): not bright once the offset is off
    s, t = cut({"aa": (pre, post)}, names={("aa", True): NEW})
    assert not free_tiles(t) & {(3, 3), (4, 4)} and (4, 3) in free_tiles(t)
    assert t[t.fire_free == 1][["row", "col"]].max().max() == 4
    assert (s.free_nodata.item(), s.free_bright.item()) == (1, 1)

def test_unusable_scenes_are_listed_but_not_cut(cut):
    a, b = image(1), image(2)
    s, t = cut({"none": (None, b), "cloud": (a, b), "wrong": (a, b), "hazy": (a, image(2, 1000)), "shadow": (a, b),
                "missing": (a, b), "moved": (a, b), "small": (a, b)},
               names={("shadow", True): NEW, ("missing", False): "", ("moved", False): product("11SKU")},
               notes={"cloud": [3, 6], "wrong": [4], "small": [2, 10]})
    assert s.status.to_dict() == {
        "none": "no pre-fire image", "cloud": "cloud over the burned area", "wrong": "mask wrong",
        "hazy": "too bright for no L2A offset (haze over the scene?)", "shadow": "used", "small": "used",
        "missing": "dates not on one tile in the metadata", "moved": "dates not on one tile in the metadata"}
    assert set(t.uid) == {"small", "shadow"}
    # Their fires still count against fire-free tiles, unless the mask itself is wrong.
    assert s.burned_cells["none"] == s.burned_cells["cloud"] == "1_0" and s.burned_cells["wrong"] == ""

def test_a_stopped_run_can_be_continued(cut, tmp_path, monkeypatch):
    data = {"aa": (image(1), image(2)), "bb": (image(3), image(4))}
    whole = cut(data, n_free=4)[1]
    assert len(whole) == 2 * (1 + 4)
    for f in ("scenes.csv", "tiles.csv"):  # as if it had stopped after bb's tiles, before bb's line in scenes.csv
        df = ci.load(tmp_path / f)
        df[(df.uid == "aa") | (f == "tiles.csv")].to_csv(tmp_path / f, index=False)
    real, calls = ci.cut_scene, []
    monkeypatch.setattr(ci, "cut_scene", lambda uid, *a: calls.append(uid) or real(uid, *a))
    assert cut(data, n_free=4)[1].equals(whole) and calls == ["bb"]

def test_patches_give_burned_tiles_and_comments(tmp_path, monkeypatch):
    """The patch file's layout: uuid_n / images (512, 512, 12), mask (512, 512, 1); comments on the patch."""
    pre, post = (np.moveaxis(image(k)[:, :512, :512], 0, -1) for k in (1, 2))
    fire = np.zeros((512, 512, 1), np.uint8)
    fire[20:120, 300:400] = 1  # tile (0, 1) only
    with h5py.File(tmp_path / "p.hdf5", "w") as f:
        for name, codes in (("aa_0", [2, 11]), ("aa_1", [3]), ("bb_0", [6])):
            f.create_dataset(f"{name}/post_fire", data=post, **hdf5plugin.BZip2())
            f[f"{name}/mask"] = fire
            if name != "aa_1":
                f[f"{name}/pre_fire"] = pre
            f[name].attrs["comments"] = np.array(codes)
    pd.DataFrame([(u, p, product()) for u in ("aa", "bb") for p in (False, True)] * 2,
                 columns=["uuid", "post", "name"]).to_parquet(tmp_path / "m.parquet")
    monkeypatch.setattr(ci, "META", tmp_path / "m.parquet")
    monkeypatch.setattr(ci, "PATCHES", tmp_path / "p.hdf5")
    assert ci.patch_comments() == {"aa": [2, 3, 11], "bb": [6]}
    ci.main(["cut", str(ci.PATCHES), "--out", str(tmp_path / "out")])
    s, t = ci.load(tmp_path / "out/scenes.csv").set_index("uid"), ci.load(tmp_path / "out/tiles.csv")
    assert s.status.to_dict() == {"aa_0": "used", "aa_1": "no pre-fire image", "bb_0": "cloud over the burned area"}
    assert t.file.tolist() == ["aa_0_r0_c1.npz"]
    assert (t.scene.item(), t.source.item(), t.fire_free.item()) == ("aa", "patch", 0)
    assert s.burned_cells["aa_0"] == "" and s.comments["aa_0"] == "2-11"
    z = np.load(tmp_path / "out/aa_0_r0_c1.npz")
    assert np.array_equal(z["B12"], np.stack([pre[:256, 256:, 11], post[:256, 256:, 11]]))

# grouping
def tiles(*rows):
    """rows: (uid, row, col, fire_free, bright_t2)"""
    t = pd.DataFrame(rows, columns=["uid", "row", "col", "fire_free", "bright_t2"])
    return t.assign(bright_t1=0.0, scene=t.uid.str[0], source=np.where(t.uid.str.len() > 1, "patch", "full"))

def scenes(**places):
    """uid = (Sentinel-2 tile, burned_cells)"""
    s = pd.DataFrame([(u, product(p), cells) for u, (p, cells) in places.items()],
                     columns=["uid", "post_product", "burned_cells"])
    return s.assign(scene=s.uid.str[0], source=np.where(s.uid.str.len() > 1, "patch", "full"))

def test_same_ground_goes_to_one_fold():
    uids = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMN"
    s = scenes(**{u: (f"10SG{'ABCDEFGHJKLMN'[i % 13]}", "") for i, u in enumerate(uids)})
    t = ci.group(s, tiles(*((u, r, 0, 0, 0.0) for i, u in enumerate(uids) for r in range(1 + i % 5))))
    assert len(t) == 120 and t.place.nunique() == 13 and (t.groupby("place").fold.nunique() == 1).all()
    sizes = t.fold.value_counts()
    assert len(sizes) == 5 and sizes.max() - sizes.min() <= 8

def test_cloudy_tiles_and_ground_that_burned_in_another_scene_are_dropped():
    s = scenes(a=("10SGJ", "1_1"), b=("10SGJ", "2_2 3_3"), c=("11SKU", "4_4"))
    t = ci.group(s, tiles(("a", 1, 1, 0, 0.0), ("a", 2, 2, 1, 0.0), ("a", 4, 4, 1, 0.0), ("b", 2, 2, 0, 0.5)))
    assert (t.uid + t.row.astype(str)).tolist() == ["a1", "a4"]

def test_full_scene_wins_over_its_patches():
    s = scenes(a=("10SGJ", ""), a_0=("10SGJ", ""), d_0=("10SGJ", ""))
    t = ci.group(s, tiles(("a", 1, 1, 0, 0.0), ("a_0", 0, 0, 0, 0.0), ("d_0", 0, 0, 0, 0.0)))
    assert t.uid.tolist() == ["a", "d_0"]
