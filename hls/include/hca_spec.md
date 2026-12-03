# HCA pipeline specification

## How the spec is split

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

## 5. Per-hazard settings

## 6. Component signatures

## 7. Exact rules

## 8. Rationale