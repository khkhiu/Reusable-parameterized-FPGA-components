# HCA pipeline specification

## How the spec is split

`hca_spec.h` includes the four headers below, so including it gives the whole spec. A component can include only the part it needs.

| Header | Sections | Contents |
|---|---|---|
| `hca_types.h` | 1-3 | Tile geometry, base types, enumerations, `SPEC_VERSION` |
| `hca_config.h` | 4 | `HcaCfg` template, inter-stage types, named configurations |
| `hca_hazards.h` | 5 | Band routing and default registers per hazard |
| `hca_components.h` | 6 | Component signatures (the only header that needs `hls_stream.h`) |

Sections 7 and 8 (exact rules, rationale) live only in this document.

## 1. Tile geometry
| Constant | Value | Meaning |
|---|---|---|
| `TILE_W`, `TILE_H` | 256 | Tile size on the 10 m grid |
| `TILE_PIX` | 65,536 | Pixels per tile, 10 m |
| `LR_W`, `LR_H` | 128 | Same tile on the 20 m grid (SCL) |
| `LR_PIX` | 16,384 | Pixels per tile, 20 m |
 
Index names for `[date][slot]` arrays:
 
| Name | Value | Meaning |
|---|---|---|
| `T1` | 0 | Pre-event date |
| `T2` | 1 | Post-event date |
| `SLOT_A` | 0 | First band of the normalised difference, ND = (A − B) / (A + B) |
| `SLOT_B` | 1 | Second band |


## 2. Base types
Listed in pipeline order.
 
| Type | C++ type | Range or format | Meaning |
|---|---|---|---|
| `dn_t` | `ap_uint<16>` | 0 to 65,535 | Sentinel-2 L2A digital number. 0 means no data |
| `l2a_off_t` | `ap_uint<16>` | 0 to 65,535 | L2A offset register, DN units |
| `scl_t` | `ap_uint<4>` | 0 to 15 | SCL class code. Only 0 to 11 are defined |
| `band_t` | `ap_int<17>` | −65,536 to 65,535 | DN minus the L2A offset. C1 output stays within ±65,535; C2 can saturate to the full range |
| `cnt_t` | `ap_uint<17>` | 0 to 131,071 | Pixel counter. 17 bits because a full tile counts to 65,536 |
| `gain_t` | `ap_ufixed<16, 2>` | Q2.14, [0, 4) | C2 gain |
| `boff_t` | `ap_int<16>` | −32,768 to 32,767 | C2 offset, DN units |
| `frac_t` | `ap_ufixed<16, 0>` | Q0.16, [0, 1) | C6 tile fraction P |
| `clsmask_t` | `ap_uint<12>` | 1 bit per SCL class | 1 = invalid |
| `flag_t` | `ap_uint<2>` | 0 to 2 used | C6 tile decision (`TileFlag`) |
 
# 3. Enumerations
 
**`Dir`**, the direction of change that counts:
 
| Value | Meaning |
|---|---|
| `DIR_LOSS` = 0 | Change if delta < −T |
| `DIR_GAIN` = 1 | Change if delta > T |
 
**`TileFlag`**, the C6 decision:
 
| Value | Meaning |
|---|---|
| `FLAG_NO_CHANGE` = 0 | Enough valid pixels, change fraction not above P |
| `FLAG_CHANGE` = 1 | Change fraction above P |
| `FLAG_INSUFFICIENT` = 2 | valid_count < V_min |
 
**`SclClass`**, the Sentinel-2 L2A Scene Classification codes:
 
| Code | Name | Code | Name |
|---|---|---|---|
| 0 | `SCL_NO_DATA` | 6 | `SCL_WATER` |
| 1 | `SCL_SATURATED` | 7 | `SCL_UNCLASSIFIED` |
| 2 | `SCL_DARK` | 8 | `SCL_CLOUD_MED` |
| 3 | `SCL_CLOUD_SHADOW` | 9 | `SCL_CLOUD_HIGH` |
| 4 | `SCL_VEGETATION` | 10 | `SCL_CIRRUS` |
| 5 | `SCL_NOT_VEGETATED` | 11 | `SCL_SNOW` |
 
**`INVALID_BASE`** = `0x70B` (bits 0, 1, 3, 8, 9, 10) lists the classes that are invalid in every configuration: no data, saturated, cloud shadow, medium cloud, high cloud and cirrus.

## 4. Configuration

`HcaCfg<W_ND, DIR, HARM_EN, ND_PIPE>` gathers every compile-time choice into one type, so each component is written once and instantiated per configuration.
 
| Parameter | Allowed | Default | Meaning |
|---|---|---|---|
| `W_ND` | 6 to 18 (`static_assert`) | | Total bits of the ND value |
| `DIR` | `DIR_LOSS`, `DIR_GAIN` | | Direction of change that counts |
| `HARM_EN` | `true`, `false` | `true` | Whether C2 is instantiated |
| `ND_PIPE` | 0, 1 or 2 (`static_assert`) | 2 | Divider in C4: 0 the tool's own, 1 restoring on the full-width remainder, 2 restoring on a 19-bit remainder (smallest). Hardware only; results don't change |
 
`F_ND = W_ND − 2` is the number of fractional bits.
 
**Derived types.** All three carry F_ND fractional bits.
 
| Type | C++ type | Range | Used for |
|---|---|---|---|
| `nd_t` | `ap_fixed<W_ND, 2>` | [−2, 2), values in [−1, 1] | C4 output |
| `delta_t` | `ap_fixed<W_ND + 1, 3>` | [−4, 4), values in [−2, 2] | C5 internal |
| `thr_t` | `ap_ufixed<W_ND − 1, 1>` | [0, 2) | Threshold register T |
 
**Stream payloads**, one per pixel unless stated:
 
| Struct | Link | Fields |
|---|---|---|
| `band_px_t` | C1 → C2 → C4 | `b[date][slot]`: offset-corrected bands for both dates. `nodata[date]`: a DN of that date is 0 |
| `nd_px_t` | C4 → C5 | `nd[date]`: normalised difference per date. `valid[date]`: A + B > 0 and not no-data |
| `chg_px_t` | C5 → C6 | 2 bits, index only. `change`: threshold crossed and valid. `valid`: ND computable on both dates |
| `mask_px_t` | C3 → C6 | 1 bit. `valid`: SCL usable on both dates |
| `tile_result_t` | C6 output, once per tile | `flag`, `change_count`, `valid_count` |
 
**Registers.** `regs_t` is the host-side bundle of every runtime register.
 
| Register | Type | Indexed | Read by |
|---|---|---|---|
| `l2a_offset` | `l2a_off_t` | [date] | C1 |
| `gain` | `gain_t` | [date][slot] | C2 |
| `offset` | `boff_t` | [date][slot] | C2 |
| `invalid_classes` | `clsmask_t` | | C3 |
| `T` | `thr_t` | | C5 |
| `P` | `frac_t` | | C6 |
| `V_min` | `cnt_t` | | C6 |
 
**Named configurations.** Only R0, R1 and R3 exist so far. Later reuse cases get a typedef when they are implemented.
 
| Typedef | Parameters | Case |
|---|---|---|
| `CfgLandslide16` | `<16, DIR_LOSS>` | R0 base: NDVI loss |
| `CfgFlood16` | `<16, DIR_GAIN>` | R1: NDWI gain |
| `CfgLandslide8` | `<8, DIR_LOSS>` | R3: precision variant |
| `CfgLandslide16Min` | `<16, DIR_LOSS, false>` | Minimal pipeline (build phase 2): harmonisation compiled out, and C3 replaced by an all-valid mask stub in the top |


## 5. Per-hazard settings

**Bands.** `S2Band` names the 10 m Sentinel-2 bands used so far: B03 (green), B04 (red), B08 (NIR).
 
**Routing** says which band goes into each slot:
 
| Constant | Slot A | Slot B | Index |
|---|---|---|---|
| `ROUTE_LANDSLIDE` | B08 | B04 | NDVI |
| `ROUTE_FLOOD` | B03 | B08 | NDWI |
 
**Invalid classes.** `INVALID_LANDSLIDE` is `INVALID_BASE` plus water. `INVALID_FLOOD` is `INVALID_BASE` alone, because water is what a flood alert looks for.
 
**Defaults**, set by `common_defaults()`, `landslide_defaults()` and `flood_defaults()`:
 
| Register | Landslide | Flood | Note |
|---|---|---|---|
| `l2a_offset` | 1000 | 1000 | For processing baseline 04.00 and later |
| `gain` | 1.0 | 1.0 | Harmonisation off in effect |
| `offset` | 0 | 0 | |
| `V_min` | 16,384 | 16,384 | `TILE_PIX / 4` |
| `invalid_classes` | `INVALID_LANDSLIDE` | `INVALID_FLOOD` | |
| `T` | 0.2 | 0.2 | Placeholder |
| `P` | 0.001 | 0.05 | Placeholder. Landslide is low because shallow landslides are small |

 
## 6. Component signatures
 
| Component | Function | Inputs | Output | Notes |
|---|---|---|---|---|
| U | `u_upsample_scl` | One SCL stream, `LR_PIX` values | `TILE_PIX` values | Not templated |
| C1 | `c1_band_sync` | Four DN streams (A and B for each date), `TILE_PIX` values each; `l2a_offset` per date | `band_px_t` | Synchronises the band streams and subtracts the L2A offset |
| C2 | `c2_harmonise` | `band_px_t`; `gain`, `offset` | `band_px_t` | Radiometric harmonisation. Instantiated only when `Cfg::HARM_EN` |
| C3 | `c3_mask` | Two SCL streams, `LR_PIX` values each; `invalid_classes` | `mask_px_t` | Validity mask. Instantiates one U per date internally |
| C4 | `c4_nd` | `band_px_t` | `nd_px_t` | Normalised difference for both dates |
| C5 | `c5_temporal` | `nd_px_t`; `T` | `chg_px_t` | Temporal comparison, index only (no mask input) |
| C6 | `c6_tile` | `chg_px_t`, `mask_px_t`; `P`, `V_min` | `tile_result_t`, one-element stream | Mask combination, tile accumulation and decision |
 
C6 hands its result out through a one-element stream because that is legal inside a dataflow region on every tool version, unlike scalar outputs.
 
## 7. Exact rules
 
### Notation
 
- Every value is a raw integer. A fixed-point value with F fractional bits is stored as value × 2^F.
- `floor()` rounds toward −∞. In both C++ and numpy, `>>` on a signed value is a floor.
- Comparisons are strict unless written otherwise.
- `F = Cfg::F_ND = W_ND − 2`. `nd_t`, `delta_t` and `thr_t` all carry F fractional bits, so C5 compares raw integers with no alignment shift.
 
### Registers
 
Host values convert with `ap_fixed`'s default quantization, AP_TRN:
 
```
raw = floor(value × 2^frac_bits)
```
 
| Register | Format | Example |
|---|---|---|
| `T` (`thr_t`) | `ap_ufixed<W_ND−1, 1>`, F fractional bits | 0.2 → 3276 at W_ND = 16, → 12 at W_ND = 8 |
| `P` (`frac_t`) | Q0.16 | 0.001 → 65, 0.05 → 3276 |
| `gain` (`gain_t`) | Q2.14 | 1.0 → 16384 |
 
A value outside the register's range is a host error. The model raises an error, where the C++ type would silently wrap.
 
### U, `u_upsample_scl` (nearest neighbour, 2×)
 
```
out[r][c] = in[r >> 1][c >> 1]        for r, c in [0, 256)
```
 
Both streams are row-major. Each input row is emitted on two consecutive output rows.
 
### C1, `c1_band_sync` (per date d, slot s)
 
```
b[d][s]   = dn[d][s] − l2a_offset[d]                 // exact, fits band_t
nodata[d] = (dn[d][SLOT_A] == 0) || (dn[d][SLOT_B] == 0)
```
 
C1 does not test DN = 65535. Saturated pixels are removed by SCL class 1 in C3.
 
### C2, `c2_harmonise` (per date d, slot s; g = raw Q2.14 gain, o = offset)
 
```
acc      = g × b[d][s] + o × 2^14 + 2^13             // exact, fits 34-bit signed
b'[d][s] = sat17(floor(acc / 2^14))                  // round half up, saturate to [−65536, 65535]
```
 
- This is exactly `ap_fixed<17, 17, AP_RND, AP_SAT>` applied to the exact product plus offset.
- `nodata` passes through unchanged.
- gain = 1.0 with offset = 0 is an exact identity.
- When `!HARM_EN`, C2 is absent.
 
### C3, `c3_mask` (per 10 m pixel; k_d = upsampled SCL code of date d)
 
```
ok_d  = (k_d <= 11) && !invalid_classes[k_d]          // codes 12..15 always invalid
valid = ok_T1 && ok_T2
```
 
### C4, `c4_nd` (per date d)
 
```
s   = A + B ;   dlt = A − B                           // 18-bit signed
valid[d] = !nodata[d] && (s > 0)
mag = floor((2 × |dlt| × 2^F + s) / (2 × s))          // |ND| rounded half away from zero
mag = min(mag, 2^F)                                   // clamp to 1.0
nd[d] = valid[d] ? sign(dlt) × mag : 0
```
 
- The numerator is below 2^(F+19), so 33 bits at W_ND = 16 and 35 bits at W_ND = 18. The denominator is at most 19 bits.
- Recommended shortcut: if |dlt| ≥ s, output ±2^F directly. The divider then only needs an (F+1)-bit quotient.
 
### C5, `c5_temporal`
 
```
delta  = nd[T2] − nd[T1]                              // exact in delta_t
valid  = valid[T1] && valid[T2]
change = valid && (DIR == DIR_LOSS ? delta < −T : delta > T)
```
 
### C6, `c6_tile` (over the TILE_PIX pixels of one tile)
 
```
v            = chg.valid && mask.valid
valid_count  = Σ v
change_count = Σ (chg.change && v)
flag = (valid_count < V_min)                    ? FLAG_INSUFFICIENT
     : ((change_count << 16) > P × valid_count) ? FLAG_CHANGE        // 34-bit compare
     :                                            FLAG_NO_CHANGE
```
 
### The decision slot (H3)

A slot replaces C4 and C5. It reads C2's `band_px_t` and writes C5's `chg_px_t`, one per pixel. Every slot has the same valid bit as C4 and C5:

```
s_d    = A_d + B_d                                     // 18-bit signed
valid  = !nodata[T1] && !nodata[T2] && s_T1 > 0 && s_T2 > 0
change = valid && decision
```

**`slot_rule`**, the threshold rule without a division (loss only, exact):

```
d_d      = min(max(A_d − B_d, −s_d), s_d)              // C4's clamp
u        = d_T2 × 2^F + T × s_T2                       // 33-bit signed for any T
decision = s_T1 × u < (d_T1 × s_T2) × 2^F              // 51-bit signed
```

It is C4 and C5 without the rounding of ND, so it can differ from them on pixels right at the threshold.

**`slot_mlp`**, the 4-8-1 network: `model/slot_mlp.py` is its specification.

## 8. Rationale
 
**Registers truncate.** AP_TRN is what a plain C++ assignment to an `ap_ufixed` does, so the host code needs no special rounding. The cost is a small downward bias: T = 0.2 becomes 0.19995 at W_ND = 16 and 0.1875 at W_ND = 8. Pick real thresholds with this in mind.
 
**U uses nearest neighbour.** SCL codes are categories, so interpolating between them would produce meaningless classes.
 
**C1 flags no-data if either band is 0.** A zero in one band can still give A + B > 0 and a plausible-looking but meaningless ND. This was carried over from the v2 spec.
 
**C1 leaves saturation to SCL.** L2A marks saturated or defective pixels as SCL class 1, which is invalid in every configuration (`INVALID_BASE`). This assumes SCL class 1 catches every saturated pixel in the bands used. Check it on the first real tile pair.
 
**C2 rounds half up and saturates.** Rounding costs one adder and avoids the downward bias of plain truncation. It also matches `AP_RND`, so an implementation can just use `ap_fixed` types. Saturation is needed because gain can reach almost 4, which overflows `band_t`. At the default registers (gain = 1.0, offset = 0) the stage is an exact identity, so turning harmonisation on changes nothing until the registers do.
 
**C3 treats codes 12 to 15 as invalid.** L2A defines only 0 to 11, so anything else is corrupted input.
 
**C4 rounds half away from zero.** This keeps ND antisymmetric (swapping A and B negates the result exactly) and within ±0.5 LSB of the true value wherever it isn't clamped. The clamp is needed because a band can be negative after the L2A offset (DN < offset), which makes |A − B| > A + B. Requiring A + B > 0 removes the divide-by-zero and negative-denominator cases.
 
**C5 and C6 use strict comparisons.** Every boundary then has one exact, testable behaviour, and the tests check the exact boundary case.
 
**C6 multiplies instead of dividing.** `change_count / valid_count > P` becomes `change_count × 2^16 > P × valid_count`, which avoids a divider. FLAG_INSUFFICIENT keeps "couldn't see enough of the tile" separate from "saw it and nothing changed".