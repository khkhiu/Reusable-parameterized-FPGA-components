# data/

| File | What it is |
|---|---|
| `scenes.json` | The events: hazard, area of interest, search window and the pinned pre/post item IDs, with sources |
| `fetch_tiles.py` | Finds and picks pre/post dates, cuts the AOI into 256 × 256 tile pairs, and gives a first look with the reference model |
| `scl_check.py` | For a burn event: which SCL classes burned ground gets, to choose the burn configuration's C3 class set |
| `tests/` | Offline tests (fake scenes, no network) |
| `pytest.ini` | Makes `python -m pytest` list each test by name |
| `crops/<event>/` | Output: one `.npz` per tile (not committed) and `index.csv` (committed) |

```
cd data
pip install -r requirements.txt
python -m pytest                             # 21 tests, offline, listed by name
python fetch_tiles.py search jolster_2019     # candidate dates and how clear the AOI is on each
python fetch_tiles.py pick jolster_2019       # propose the best pre/post pair
python fetch_tiles.py fetch                   # both events, about 70 tiles, a few minutes
python fetch_tiles.py summary                 # rerun the model on existing crops
```

Imagery comes from Earth Search (Element 84's public STAC catalogue of Sentinel-2 L2A as Cloud-Optimised GeoTIFFs). No account is needed, and only the AOI windows are downloaded.

## Adding an event

Any area and event works, as long as the hazard is one the pipeline has a config for (landslide or flood). Add an entry to `scenes.json` without `t1`/`t2`:

```json
"my_event": {
 "hazard": "flood",
 "event_date": "2024-09-14",
 "description": "...",
 "aoi_lonlat": [min_lon, min_lat, max_lon, max_lat],
 "search": {"start": "2024-08-15", "end": "2024-10-15"},
 "sources": ["..."]
}
```

Then `python fetch_tiles.py pick my_event --write` pins the pair, and `fetch my_event` cuts the tiles. Pinned IDs keep results tied to exact images even if the catalogue reprocesses a scene later.

`pick` rules: both images on the same MGRS tile and processing baseline; the whole AOI inside the scene; at least `--min-valid` (default 90%) of the AOI hazard-valid on each date; `t1` strictly before the event date and `t2` strictly after (an image from the event day may predate the event). It takes the latest good `t1` and the earliest good `t2`, to keep seasonal change out. Across tiles and baselines, the newest baseline wins, then the shortest gap. If nothing qualifies, it says how clear the best candidates were on each side.

The AOI must fit inside one Sentinel-2 scene (a 110 km MGRS tile). If it crosses a scene edge, `fetch` stops and says by how much. Neighbouring tiles overlap by about 10 km, so `pick` often finds one that contains the whole AOI. Otherwise shrink the AOI.

## Events

| Event | Hazard | MGRS tile | Pre | Post | Tiles |
|---|---|---|---|---|---|
| `jolster_2019` | Landslide, 30 Jul 2019 | 32VLP | 2019-07-28 | 2019-08-27 | 5 × 5 |
| `spain_2019` | Flood (DANA), 12–13 Sep 2019 | 30SXH | 2019-09-03 | 2019-09-18 | 5 × 9 |

The pinned items are all Collection 1 (processing baseline 05.00). Earth Search also has each 2019 scene as an original-processing item (`_0`, baseline 02.13). Use one processing version for both dates: the cloud estimates and the L2A offset differ between them.

The Jølster post-event date is four weeks after the storm because it is the first scene that is clear across the whole tile. Run `search` to see whether 2 or 5 August is clear over the AOI itself. If so, change `t2` in `scenes.json` and fetch again.

## Burn events (before R2)

The pipeline has no burn configuration until R2, so `fetch` and `summary` skip burn events with a note. `search` and `pick` work: they judge a date by cloud classes only (no-data, saturated, medium/high cloud, cirrus), because whether SCL labels burned ground as cloud shadow or dark area is still open. Fires last weeks, so a burn event sets `event_end` as well as `event_date`. `t1` is before `event_date`, and `t2` is after `event_end`.

```
python fetch_tiles.py search carr_2018
python fetch_tiles.py pick carr_2018 --write
python scl_check.py carr_2018                  # result also saved to crops/carr_2018/scl_check.txt
```

`scl_check.py` reads B08 (averaged to 20 m), B12 and SCL over the AOI. It marks pixels with dNBR ≥ 0.27 as burned and dNBR < 0.1 as unburned (Key and Benson classes; change these with `--burned` and `--unburned`). It then tabulates each group's SCL classes and reports how many burned pixels the base invalid set would mask. Cloud also lowers NBR, so cloud classes among the "burned" pixels mean a cloudy `t2`, not burn.

## Notes

- **L2A offset.** Read from each band asset's own raster metadata (`offset −0.1` at `scale 0.0001` means 1000 DN), then cross-checked against the processing baseline. Flags such as `earthsearch:boa_offset_applied` have changed meaning over time, so they aren't used.
- **Grid.** Tiles are cut on the 10 m grid, starting on an even pixel so each 2 × 2 block lines up with one 20 m SCL pixel, which is what U assumes.
- **AOI.** Given in lon/lat (`aoi_lonlat`), or in the scene's own CRS (`aoi` plus `aoi_crs`). A lon/lat box reprojected to UTM grows slightly, so the grid can cover a little more than the box.
- **`index.csv`.** One row per tile: the hazard-valid share of pixels on each date, the reference model's flag and counts at the default (placeholder) registers, and a content hash. It shows which tiles to pick for `make_vectors.py --real`, and where the thresholds need work.