# model/
 
| File | What it is |
|---|---|
| `reference_model.py` | Bit-accurate Python model of the pipeline. Implements section 7 of `hls/include/hca_spec.md` |
| `make_vectors.py` | Generates test vectors for the HLS testbenches from the model |
| `tests/` | pytest suites for both |
| `requirements.txt` | numpy, pytest |
| `pytest.ini` | Makes `python -m pytest` list each test by name |
 
```
cd model
pip install -r requirements.txt
python -m pytest                  # 57 tests, listed by name
python make_vectors.py --list      # what each case exercises
python make_vectors.py             # all configs and cases -> ../vectors (about 175 MB, under 1 s)
python make_vectors.py --configs CfgLandslide16Min --cases block_change nd_edges
python make_vectors.py --real ../data/crops/jolster_2019/jolster_2019_r2_c1.npz   # add chosen real crops
```
 
## Vectors
 
The binaries are not committed. Generation is deterministic, so `vectors/MANIFEST.json` (committed) records the expected tile result and the SHA-256 of every file. A fresh run must reproduce it exactly.
 
### Layout
 
```
vectors/<config>/<case>/
  meta.json              config, raw register values, expected tile result, notes, file hashes
  dn_a_t1.u16  dn_b_t1.u16  dn_a_t2.u16  dn_b_t2.u16      C1 inputs, one stream each
  scl_t1.u8    scl_t2.u8                                  C3 inputs (20 m)
  u_scl_t1.u8  u_scl_t2.u8                                U outputs (10 m)
  c1_band.i32  c1_nodata.u8                               C1 output
  c2_band.i32                                             C2 output (only if HARM_EN)
  c3_valid.u8                                             C3 output (only if the config has C3)
  c4_nd.i32    c4_valid.u8                                C4 output
  c5_change.u8 c5_valid.u8                                C5 output
  c6_result.u32                                           C6 output: flag, change_count, valid_count
  nd_edges.csv                                            nd_edges case only: the edge pairs, readable
```
 
- Every file is raw little-endian with no header. The extension is the type: `u8`, `u16`, `i32`, `u32`. Booleans are `u8` 0 or 1.
- Pixels are in stream order: row-major, one tile per file (`TILE_PIX` or `LR_PIX` records).
- Multi-field records are interleaved per pixel in the same order as the struct fields. `c1_band.i32` has 4 values per pixel, `b[T1][A], b[T1][B], b[T2][A], b[T2][B]`. `c1_nodata`, `c4_nd` and `c4_valid` have 2 per pixel, T1 then T2.
- Fixed-point values are raw integers: `c4_nd` holds ND × 2^F_ND.
- With HARM_EN, C4's input is `c2_band.i32`. Without it, C4 reads `c1_band.i32`. Either way `nodata` comes from `c1_nodata.u8`.
 
A component testbench reads the previous stage's expected output as its input and compares its own output with the next file, so each component is checked in isolation. For example, C4's testbench reads `c2_band.i32` + `c1_nodata.u8` and must match `c4_nd.i32` + `c4_valid.u8` bit for bit.
 
### Configurations
 
`CfgLandslide16`, `CfgFlood16`, `CfgLandslide8` and `CfgLandslide16Min`. Each uses its hazard's default registers unless a case overrides them (`regs_raw` in `meta.json` is what to load). `CfgLandslide16Min` models the build-phase-2 top: no C2, and an all-valid stub in place of C3. It skips the five cases that need C2 or C3.
 
### Cases
 
Run `--list` for the one-line purpose of each. The generator checks itself: each case states what it must exercise, and generation fails if the model output doesn't show it. For example, `nd_edges` must contain rounding ties of both signs, exact ±1, clamps and A + B ≤ 0. `threshold_boundary` must have deltas of exactly T − 1, T and T + 1. `p_boundary_equal` must land exactly on the P comparison.
 
`nodata_saturation` documents a known gap. A DN of 65535 that SCL doesn't mark as saturated passes C3 and can raise a false alert (it does under `CfgFlood16`). This is the assumption noted in §8 of the spec doc.
 
### Real crops (`--real`)
 
One `.npz` per tile pair, as written by `data/fetch_tiles.py`. Pass files or directories; pick a few tiles per event (an alert, a quiet one, a cloudy one) rather than all of them, since each becomes a full vector per config.
 
| Key | Shape, dtype | Meaning |
|---|---|---|
| `B03`, `B04`, `B08` | (2, 256, 256) uint16 | Band DNs, [date][row][col], T1 then T2 |
| `SCL` | (2, 128, 128) uint8 | SCL codes, 20 m |
| `l2a_offset` | (2,) int | L2A offset per date: 1000 for processing baseline 04.00 and later, 0 before |
| `meta` | JSON string | Optional. `hazard` decides which configs use the crop; also event, item IDs, dates, tile position |
 
Each crop goes only to configs of its own hazard (landslide: `CfgLandslide16`, `CfgLandslide8`, `CfgLandslide16Min`; flood: `CfgFlood16`). A crop without `meta` goes to every config. Each config routes the bands it needs (landslide: B08, B04; flood: B03, B08), and the case is named `real_<file stem>`.
 
