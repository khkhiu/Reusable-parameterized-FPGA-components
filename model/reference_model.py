"""
Bit-accurate Python model of the HCA pipeline.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import IntEnum
import math
import numpy as np

SPEC_VERSION = 4

# Tile geometry: 256 x 256 on the 10 m grid, 128 x 128 on the 20 m grid
TILE_W = TILE_H = 256
TILE_PIX = TILE_W * TILE_H
LR_W, LR_H = TILE_W // 2, TILE_H // 2
LR_PIX = LR_W * LR_H
T1, T2 = 0, 1  # date: pre-event, post-event
SLOT_A, SLOT_B = 0, 1  # ND = (A - B) / (A + B)

# Type ranges (inclusive)
DN_MAX = 0xFFFF  # dn_t, l2a_off_t: ap_uint<16>
BAND_MIN, BAND_MAX = -(1 << 16), (1 << 16) - 1  # band_t: ap_int<17>
BOFF_MIN, BOFF_MAX = -(1 << 15), (1 << 15) - 1  # boff_t: ap_int<16>
GAIN_FRAC = 14  # gain_t: Q2.14
FRAC_FRAC = 16  # frac_t: Q0.16
CNT_MAX = (1 << 17) - 1  # cnt_t: ap_uint<17>

class Dir(IntEnum):
    LOSS = 0  # change if delta < -T
    GAIN = 1  # change if delta > T

class TileFlag(IntEnum):
    NO_CHANGE, CHANGE, INSUFFICIENT = 0, 1, 2

# SCL codes 0-11, in order
SclClass = IntEnum("SclClass", [(n, i) for i, n in enumerate(
    "NO_DATA SATURATED DARK CLOUD_SHADOW VEGETATION NOT_VEGETATED WATER UNCLASSIFIED "
    "CLOUD_MED CLOUD_HIGH CIRRUS SNOW".split())])

def class_mask(*classes):
    return sum(1 << c for c in classes)

S = SclClass
INVALID_BASE = class_mask(S.NO_DATA, S.SATURATED, S.CLOUD_SHADOW, S.CLOUD_MED, S.CLOUD_HIGH, S.CIRRUS)
assert INVALID_BASE == 0x70B

@dataclass(frozen=True)
class HcaCfg:
    W_ND: int
    DIR: Dir
    HARM_EN: bool = True
    ND_PIPE: int = 0  # hardware only
    F_ND = property(lambda s: s.W_ND - 2)  # fractional bits of nd_t, delta_t, thr_t
    ONE = property(lambda s: 1 << s.F_ND)  # raw 1.0 in nd_t
    T_MAX = property(lambda s: (1 << (s.W_ND - 1)) - 1)  # thr_t: ap_ufixed<W_ND - 1, 1>

    def __post_init__(self):
        if not 6 <= self.W_ND <= 18:
            raise ValueError("W_ND out of supported range")
        if self.ND_PIPE < 0:
            raise ValueError("ND_PIPE must be >= 0")

CfgLandslide16 = HcaCfg(16, Dir.LOSS)  # R0: NDVI loss
CfgFlood16 = HcaCfg(16, Dir.GAIN)  # R1: NDWI gain
CfgBurn16 = HcaCfg(16, Dir.LOSS)  # R2, H3: NBR loss
CfgLandslide8 = HcaCfg(8, Dir.LOSS)  # R3: precision variant
CfgLandslide16Min = HcaCfg(16, Dir.LOSS, HARM_EN=False)  # build phase 2

def to_raw_ufixed(value, width, frac):
    """ap_ufixed bits for a host double (AP_TRN). Raises instead of wrapping."""
    raw = math.floor(value * (1 << frac))
    if not 0 <= raw < (1 << width):
        raise ValueError(f"{value} does not fit ap_ufixed<{width}, {width - frac}>")
    return raw

@dataclass
class Regs:
    """Runtime registers (regs_t), fixed-point fields as raw ints."""
    l2a_offset: list = field(default_factory=lambda: [0, 0])  # [date]
    gain: list = field(default_factory=lambda: [[0, 0], [0, 0]])  # [date][slot], Q2.14
    offset: list = field(default_factory=lambda: [[0, 0], [0, 0]])  # [date][slot]
    invalid_classes: int = 0  # 12-bit, 1 = invalid
    T: int = 0  # F_ND fractional bits
    P: int = 0  # Q0.16
    V_min: int = 0

    def check(self, cfg):
        for name, lo, hi in [("l2a_offset", 0, DN_MAX), ("gain", 0, 0xFFFF), ("offset", BOFF_MIN, BOFF_MAX),
                             ("invalid_classes", 0, 0xFFF), ("T", 0, cfg.T_MAX), ("P", 0, 0xFFFF),
                             ("V_min", 0, CNT_MAX)]:
            for v in np.ravel(getattr(self, name)):
                if not lo <= int(v) <= hi:
                    raise ValueError(f"{name} = {v} outside [{lo}, {hi}]")

# Per-hazard settings: (slot A, slot B) bands, invalid classes, default P
S2_B03, S2_B04, S2_B08, S2_B12 = 3, 4, 8, 12
ROUTE_LANDSLIDE, ROUTE_FLOOD, ROUTE_BURN = (S2_B08, S2_B04), (S2_B03, S2_B08), (S2_B08, S2_B12)  # NDVI, NDWI, NBR
INVALID_LANDSLIDE, INVALID_FLOOD = INVALID_BASE | class_mask(S.WATER), INVALID_BASE
INVALID_BURN = INVALID_BASE  # masks 0.0% of the Carr fire's burned pixels (data/crops/carr_2018/scl_check.txt)

def _defaults(cfg, invalid, P):
    return Regs(l2a_offset=[1000, 1000],  # processing baseline >= 04.00
                gain=[[to_raw_ufixed(1.0, 16, GAIN_FRAC)] * 2 for _ in range(2)],
                invalid_classes=invalid, V_min=TILE_PIX // 4,
                T=to_raw_ufixed(0.2, cfg.W_ND - 1, cfg.F_ND),  # PLACEHOLDER
                P=to_raw_ufixed(P, 16, FRAC_FRAC))  # PLACEHOLDER

def landslide_defaults(cfg):
    return _defaults(cfg, INVALID_LANDSLIDE, 0.001)

def flood_defaults(cfg):
    return _defaults(cfg, INVALID_FLOOD, 0.05)

def burn_defaults(cfg):
    return _defaults(cfg, INVALID_BURN, 0.05)

ROUTES = {"landslide": ROUTE_LANDSLIDE, "flood": ROUTE_FLOOD, "burn": ROUTE_BURN}
DEFAULTS = {"landslide": landslide_defaults, "flood": flood_defaults, "burn": burn_defaults}

def crop_inputs(z, cfg, hazard):
    """(dn, scl_lr, regs) for a real crop from data/fetch_tiles.py."""
    a, b = ROUTES[hazard]
    regs = DEFAULTS[hazard](cfg)
    regs.l2a_offset = [int(v) for v in z["l2a_offset"]]
    dn = np.stack([z[f"B{a:02d}"], z[f"B{b:02d}"]], axis=1)  # [date][slot][row][col]
    return dn.astype(np.int64), z["SCL"].astype(np.int64), regs

# Components
def _i64(x):
    return np.asarray(x, dtype=np.int64)

def _bcast(x, ndim):  # [date] or [date][slot] registers against [date][slot][...]
    x = _i64(x)
    return x.reshape(x.shape + (1,) * (ndim - x.ndim))

def u_upsample_scl(scl_lr):
    """U: (128, 128) -> (256, 256), out[r][c] = in[r >> 1][c >> 1]."""
    scl_lr = _i64(scl_lr)
    if scl_lr.shape != (LR_H, LR_W):
        raise ValueError(f"SCL tile must be {(LR_H, LR_W)}, got {scl_lr.shape}")
    return scl_lr.repeat(2, axis=0).repeat(2, axis=1)

def c1_band_sync(dn, l2a_offset):
    """C1: returns (band[date][slot][...], nodata[date][...])."""
    dn = _i64(dn)
    if dn.min() < 0 or dn.max() > DN_MAX:
        raise ValueError("DN outside uint16")
    return dn - _bcast(np.reshape(l2a_offset, (2, 1)), dn.ndim), (dn[:, SLOT_A] == 0) | (dn[:, SLOT_B] == 0)

def c2_harmonise(b, gain, offset):
    """C2: round half up, saturate to band_t."""
    b = _i64(b)
    acc = _bcast(gain, b.ndim) * b + (_bcast(offset, b.ndim) << GAIN_FRAC) + (1 << (GAIN_FRAC - 1))
    return np.clip(acc >> GAIN_FRAC, BAND_MIN, BAND_MAX)

def c3_mask_full(scl_t1, scl_t2, invalid_classes):
    """C3 on 10 m SCL codes of both dates."""
    def ok(k):
        k = _i64(k)
        if k.min() < 0 or k.max() > 15:
            raise ValueError("SCL code outside scl_t (4 bits)")
        return (k <= 11) & (((int(invalid_classes) >> np.minimum(k, 11)) & 1) == 0)
    return ok(scl_t1) & ok(scl_t2)

def c3_mask(scl_lr_t1, scl_lr_t2, invalid_classes):
    """C3 as specified: U per date, then the class test."""
    return c3_mask_full(u_upsample_scl(scl_lr_t1), u_upsample_scl(scl_lr_t2), invalid_classes)

def c4_nd(cfg, b, nodata):
    """C4: returns (nd[date][...] raw, valid[date][...])."""
    b = _i64(b)
    s, dlt = b[:, SLOT_A] + b[:, SLOT_B], b[:, SLOT_A] - b[:, SLOT_B]
    valid = ~np.asarray(nodata, bool) & (s > 0)
    s = np.where(valid, s, 1)  # no divide-by-zero on discarded lanes
    mag = np.minimum((2 * np.abs(dlt) * cfg.ONE + s) // (2 * s), cfg.ONE)
    return np.where(valid, np.sign(dlt) * mag, 0), valid

def c5_temporal(cfg, nd, nd_valid, T):
    """C5: returns (change, valid), index only."""
    delta = _i64(nd)[T2] - _i64(nd)[T1]
    valid = np.asarray(nd_valid[T1], bool) & np.asarray(nd_valid[T2], bool)
    return valid & ((delta < -int(T)) if cfg.DIR == Dir.LOSS else (delta > int(T))), valid

@dataclass(frozen=True)
class TileResult:
    flag: int
    change_count: int
    valid_count: int

def c6_tile(chg_change, chg_valid, mask_valid, P, V_min):
    """C6 over one tile."""
    v = np.asarray(chg_valid, bool) & np.asarray(mask_valid, bool)
    vc, cc = int(v.sum()), int((np.asarray(chg_change, bool) & v).sum())
    flag = (TileFlag.INSUFFICIENT if vc < int(V_min) else
            TileFlag.CHANGE if (cc << 16) > int(P) * vc else TileFlag.NO_CHANGE)
    return TileResult(int(flag), cc, vc)

def run_pipeline(cfg, regs, dn, scl_lr, mask_en=True):
    """dn (2, 2, 256, 256) [date][slot], scl_lr (2, 128, 128). mask_en=False: all-valid C3 stub.
    Returns every inter-stage value and the tile result."""
    regs.check(cfg)
    dn = _i64(dn)
    if dn.shape != (2, 2, TILE_H, TILE_W):
        raise ValueError(f"dn must be (2, 2, {TILE_H}, {TILE_W}), got {dn.shape}")
    b, nodata = c1_band_sync(dn, regs.l2a_offset)
    if cfg.HARM_EN:
        b = c2_harmonise(b, regs.gain, regs.offset)
    mask = (c3_mask(*_i64(scl_lr), regs.invalid_classes) if mask_en
            else np.ones((TILE_H, TILE_W), bool))
    nd, nd_valid = c4_nd(cfg, b, nodata)
    change, chg_valid = c5_temporal(cfg, nd, nd_valid, regs.T)
    return {"band": b, "nodata": nodata, "mask": mask, "nd": nd, "nd_valid": nd_valid,
            "change": change, "chg_valid": chg_valid,
            "tile": c6_tile(change, chg_valid, mask, regs.P, regs.V_min)}
