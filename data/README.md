# data/

| File | What it is |
|---|---|
| `scenes.json` | The events: hazard, area of interest, search window and the pinned pre/post item IDs, with sources |
| `fetch_tiles.py` | Finds candidate dates, cuts the AOI into 256 × 256 tile pairs, and gives a first look with the reference model |
| `tests/` | Offline tests (fake scenes, no network) |
| `crops/<event>/` | Output: one `.npz` per tile (not committed) and `index.csv` (committed) |

```
cd data
pip install -r requirements.txt
python -m pytest -q tests                     # 8 tests, offline
python fetch_tiles.py search jolster_2019     # candidate dates and how clear the AOI is on each
python fetch_tiles.py fetch                   # both events, about 70 tiles, a few minutes
python fetch_tiles.py summary                 # rerun the model on existing crops
```

Imagery comes from Earth Search (Element 84's public STAC catalogue of Sentinel-2 L2A as Cloud-Optimised GeoTIFFs). No account is needed, and only the AOI windows are downloaded.

## Events

| Event | Hazard | MGRS tile | Pre | Post | Tiles |
|---|---|---|---|---|---|
| `jolster_2019` | Landslide, 30 Jul 2019 | 32VLP | 2019-07-28 | 2019-08-27 | 5 × 5 |
| `spain_2019` | Flood (DANA), 12–13 Sep 2019 | 30SXH | 2019-09-03 | 2019-09-18 | 5 × 9 |

The pinned items are all Collection 1 (processing baseline 05.00). Earth Search also has each 2019 scene as an original-processing item (`_0`, baseline 02.13). Use one processing version for both dates: the cloud estimates and the L2A offset differ between them.

The Jølster post-event date is four weeks after the storm because it is the first scene that is clear across the whole tile. Run `search` to see whether 2 or 5 August is clear over the AOI itself. If so, change `t2` in `scenes.json` and fetch again.

## Notes

- **L2A offset.** Read from each band asset's own raster metadata (`offset −0.1` at `scale 0.0001` means 1000 DN), then cross-checked against the processing baseline. Flags such as `earthsearch:boa_offset_applied` have changed meaning over time, so they aren't used.
- **Grid.** Tiles are cut on the 10 m grid, starting on an even pixel so each 2 × 2 block lines up with one 20 m SCL pixel, which is what U assumes.
- **AOI.** Given in lon/lat (`aoi_lonlat`), or in the scene's own CRS (`aoi` plus `aoi_crs`). A lon/lat box reprojected to UTM grows slightly, so the grid can cover a little more than the box.
- **`index.csv`.** One row per tile: the hazard-valid share of pixels on each date, the reference model's flag and counts at the default (placeholder) registers, and a content hash. It shows which tiles to pick for `make_vectors.py --real`, and where the thresholds need work.