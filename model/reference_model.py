"""
Bit-accurate Python model of the HCA pipeline.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import IntEnum
import numpy as np
import math

SPEC_VERSION = 4

# 1 - Tile geometry
TILE_W = 256
TILE_H = 256
TILE_PIX = TILE_W * TILE_H #65536
LR_W = TILE_W // 2 #128 on the 20 m grid
LR_H = TILE_H // 2
LR_PIX = LR_W * LR_H #16384
 
T1, T2 = 0, 1  #date index: pre-event, post-event
SLOT_A, SLOT_B = 0, 1  #ND = (A - B) / (A + B)
 
# 2 - Base type ranges (inclusive), used for input checks and saturation
DN_MAX = 0xFFFF  # dn_t, l2a_off_t: ap_uint<16>
BAND_MIN, BAND_MAX = -(1 << 16), (1 << 16) - 1  # band_t: ap_int<17>
BOFF_MIN, BOFF_MAX = -(1 << 15), (1 << 15) - 1  # boff_t: ap_int<16>
GAIN_FRAC = 14  # gain_t: ap_ufixed<16, 2>, Q2.14
FRAC_FRAC = 16  # frac_t: ap_ufixed<16, 0>, Q0.16
CNT_MAX = (1 << 17) - 1  # cnt_t: ap_uint<17>

# 3 - Enumerations
class Dir(IntEnum):
    LOSS = 0  # change if delta < -T
    GAIN = 1  # change if delta > T
 
 
class TileFlag(IntEnum):
    NO_CHANGE = 0
    CHANGE = 1
    INSUFFICIENT = 2  # valid_count < V_min
 
 
class SclClass(IntEnum):
    NO_DATA = 0
    SATURATED = 1
    DARK = 2
    CLOUD_SHADOW = 3
    VEGETATION = 4
    NOT_VEGETATED = 5
    WATER = 6
    UNCLASSIFIED = 7
    CLOUD_MED = 8
    CLOUD_HIGH = 9
    CIRRUS = 10
    SNOW = 11
 
 
INVALID_BASE = 0x70B  # bits 0, 1, 3, 8, 9, 10
assert INVALID_BASE == sum(1 << c for c in (
    SclClass.NO_DATA, SclClass.SATURATED, SclClass.CLOUD_SHADOW,
    SclClass.CLOUD_MED, SclClass.CLOUD_HIGH, SclClass.CIRRUS))

# 4 - Configurations
@dataclass(frozen = True)
class HcaCfg:
    W_ND: int
    DIR: Dir
    HARM_EN: bool = True
    ND_PIPE: int = 0 # hardware only, no effect on resutls

    def __post_init__(self):
        if not 6 <= self.W_ND <= 18:
            raise ValueError("W_ND out of supported range")
        if self.ND_PIPE < 0:
            raise ValueError("ND_PIPE must be >= 0")

    @property
    def F_ND(self) -> int: #fractional bits of nd_t, delta_t and thr_t 
        return self.W_ND - 2

    @property
    def ONE(self) -> int: #raw value of 1.0 in nd_t
        return 1 << self.F_ND

    @property
    def T_MAX(self) -> int: #thr_t: ap_ufixed<W_ND - 1, 1>
        return (1 << (self.W_ND - 1)) - 1

CfgLandslide16 = HcaCfg(16, Dir.LOSS)  # R0 base: NDVI loss
CfgFlood16 = HcaCfg(16, Dir.GAIN)  # R1: NDWI gain
CfgLandslide8 = HcaCfg(8, Dir.LOSS)  # R3: precision variant
CfgLandslide16Min = HcaCfg(16, Dir.LOSS, HARM_EN=False)  # build phase 2

 # Register conversion: AP_TRN, raw = floor(value * 2^frac)
def to_raw_ufixed(value: float, width: int, frac: int) -> int:
    """Raw bits of an unsigned fixed-point register written from a host double.
 
    Multiplying a double by a power of two is exact, so floor() here gives the
    same bits as the ap_ufixed conversion. Out-of-range values raise instead of
    wrapping, because wrapping would hide a host bug.
    """
    raw = math.floor(value * (1 << frac))
    if not 0 <= raw < (1 << width):
        raise ValueError(f"{value} does not fit ap_ufixed<{width}, {width - frac}>")
    return raw
 
 
@dataclass
class Regs:
    """Every runtime register (mirrors regs_t). Fixed-point fields are raw ints."""
    l2a_offset: list = field(default_factory=lambda: [0, 0])  # [date], DN units
    gain: list = field(default_factory=lambda: [[0, 0], [0, 0]])  # [date][slot], raw Q2.14
    offset: list = field(default_factory=lambda: [[0, 0], [0, 0]])  # [date][slot], DN units
    invalid_classes: int = 0  # 12-bit mask, 1 = invalid
    T: int = 0  # raw thr_t, F_ND fractional bits
    P: int = 0  # raw Q0.16
    V_min: int = 0
 
    def check(self, cfg: HcaCfg) -> None:
        for d in (T1, T2):
            _check_range("l2a_offset", self.l2a_offset[d], 0, DN_MAX)
            for s in (SLOT_A, SLOT_B):
                _check_range("gain", self.gain[d][s], 0, (1 << 16) - 1)
                _check_range("offset", self.offset[d][s], BOFF_MIN, BOFF_MAX)
        _check_range("invalid_classes", self.invalid_classes, 0, (1 << 12) - 1)
        _check_range("T", self.T, 0, cfg.T_MAX)
        _check_range("P", self.P, 0, (1 << 16) - 1)
        _check_range("V_min", self.V_min, 0, CNT_MAX)
 
 
def _check_range(name, v, lo, hi):
    if not lo <= int(v) <= hi:
        raise ValueError(f"{name} = {v} outside [{lo}, {hi}]")

# 5 - Per-hazard settings
S2_B03, S2_B04, S2_B08 = 3, 4, 8
ROUTE_LANDSLIDE = (S2_B08, S2_B04)  # (slot A, slot B): NDVI
ROUTE_FLOOD = (S2_B03, S2_B08)  # NDWI
INVALID_LANDSLIDE = INVALID_BASE | (1 << SclClass.WATER)
INVALID_FLOOD = INVALID_BASE
 
 
def common_defaults(cfg: HcaCfg) -> Regs:
    r = Regs()
    r.l2a_offset = [1000, 1000]  # processing baseline >= 04.00
    r.gain = [[to_raw_ufixed(1.0, 16, GAIN_FRAC)] * 2 for _ in range(2)]
    r.offset = [[0, 0], [0, 0]]
    r.V_min = TILE_PIX // 4  # 16,384
    return r
 
 
def landslide_defaults(cfg: HcaCfg) -> Regs:
    r = common_defaults(cfg)
    r.invalid_classes = INVALID_LANDSLIDE
    r.T = to_raw_ufixed(0.2, cfg.W_ND - 1, cfg.F_ND)  # PLACEHOLDER
    r.P = to_raw_ufixed(0.001, 16, FRAC_FRAC)  # PLACEHOLDER
    return r
 
 
def flood_defaults(cfg: HcaCfg) -> Regs:
    r = common_defaults(cfg)
    r.invalid_classes = INVALID_FLOOD
    r.T = to_raw_ufixed(0.2, cfg.W_ND - 1, cfg.F_ND)  # PLACEHOLDER
    r.P = to_raw_ufixed(0.05, 16, FRAC_FRAC)  # PLACEHOLDER
    return r

 # Components
def _i64(x):
    return np.asarray(x, dtype=np.int64)
 
 
def u_upsample_scl(scl_lr):
    """U: (128, 128) SCL codes -> (256, 256), out[r][c] = in[r >> 1][c >> 1]."""
    scl_lr = _i64(scl_lr)
    if scl_lr.shape != (LR_H, LR_W):
        raise ValueError(f"SCL tile must be {(LR_H, LR_W)}, got {scl_lr.shape}")
    return scl_lr.repeat(2, axis=0).repeat(2, axis=1)
 
 
def c1_band_sync(dn, l2a_offset):
    """C1. dn is indexed [date][slot][...] with uint16 values.
 
    Returns (b, nodata): b[date][slot][...] as band_t raws, nodata[date][...].
    """
    dn = _i64(dn)
    if dn.min() < 0 or dn.max() > DN_MAX:
        raise ValueError("DN outside uint16")
    off = _i64(l2a_offset).reshape((2, 1) + (1,) * (dn.ndim - 2))
    b = dn - off
    nodata = (dn[:, SLOT_A] == 0) | (dn[:, SLOT_B] == 0)
    return b, nodata
 
 
def c2_harmonise(b, gain, offset):
    """C2. Round half up, then saturate to band_t. nodata is untouched by C2."""
    b = _i64(b)
    shape = (2, 2) + (1,) * (b.ndim - 2)
    g = _i64(gain).reshape(shape)
    o = _i64(offset).reshape(shape)
    acc = g * b + (o << GAIN_FRAC) + (1 << (GAIN_FRAC - 1))
    return np.clip(acc >> GAIN_FRAC, BAND_MIN, BAND_MAX)  # >> is floor in numpy
 
 
def c3_mask_full(scl_t1, scl_t2, invalid_classes):
    """C3 after upsampling: per-pixel validity from 10 m SCL codes of both dates."""
    def ok(k):
        k = _i64(k)
        if k.min() < 0 or k.max() > 15:
            raise ValueError("SCL code outside scl_t (4 bits)")
        return (k <= 11) & (((int(invalid_classes) >> np.minimum(k, 11)) & 1) == 0)
    return ok(scl_t1) & ok(scl_t2)
 
 
def c3_mask(scl_lr_t1, scl_lr_t2, invalid_classes):
    """C3 as specified: one U per date, then the class test. Returns (256, 256)."""
    return c3_mask_full(u_upsample_scl(scl_lr_t1), u_upsample_scl(scl_lr_t2),
                        invalid_classes)
 
 
def c4_nd(cfg: HcaCfg, b, nodata):
    """C4. Returns (nd[date][...] raw with F_ND fractional bits, valid[date][...])."""
    b = _i64(b)
    a_, b_ = b[:, SLOT_A], b[:, SLOT_B]
    s = a_ + b_
    dlt = a_ - b_
    valid = ~np.asarray(nodata, dtype=bool) & (s > 0)
    s_safe = np.where(valid, s, 1)  # avoid divide-by-zero on lanes that are discarded
    mag = (2 * np.abs(dlt) * cfg.ONE + s_safe) // (2 * s_safe)
    mag = np.minimum(mag, cfg.ONE)
    nd = np.where(valid, np.sign(dlt) * mag, 0)
    return nd, valid
 
 
def c5_temporal(cfg: HcaCfg, nd, nd_valid, T):
    """C5. Returns (change, valid), index only, no mask input."""
    nd = _i64(nd)
    delta = nd[T2] - nd[T1]
    valid = np.asarray(nd_valid[T1], bool) & np.asarray(nd_valid[T2], bool)
    crossed = (delta < -int(T)) if cfg.DIR == Dir.LOSS else (delta > int(T))
    return valid & crossed, valid
 
 
@dataclass(frozen=True)
class TileResult:
    flag: int
    change_count: int
    valid_count: int
 
 
def c6_tile(chg_change, chg_valid, mask_valid, P, V_min) -> TileResult:
    """C6 over one tile (all pixels in the arrays)."""
    v = np.asarray(chg_valid, bool) & np.asarray(mask_valid, bool)
    vc = int(v.sum())
    cc = int((np.asarray(chg_change, bool) & v).sum())
    if vc < int(V_min):
        flag = TileFlag.INSUFFICIENT
    elif (cc << 16) > int(P) * vc:
        flag = TileFlag.CHANGE
    else:
        flag = TileFlag.NO_CHANGE
    return TileResult(int(flag), cc, vc)
 
 
def run_pipeline(cfg: HcaCfg, regs: Regs, dn, scl_lr, mask_en: bool = True) -> dict:
    """Whole tile: dn is (2, 2, 256, 256) [date][slot][row][col], scl_lr is
    (2, 128, 128) [date][row][col]. mask_en=False models the build-phase-2
    all-valid C3 stub. Returns every inter-stage value plus the tile result.
    """
    regs.check(cfg)
    dn = _i64(dn)
    if dn.shape != (2, 2, TILE_H, TILE_W):
        raise ValueError(f"dn must be (2, 2, {TILE_H}, {TILE_W}), got {dn.shape}")
    b, nodata = c1_band_sync(dn, regs.l2a_offset)
    if cfg.HARM_EN:
        b = c2_harmonise(b, regs.gain, regs.offset)
    if mask_en:
        scl_lr = _i64(scl_lr)
        mask = c3_mask(scl_lr[T1], scl_lr[T2], regs.invalid_classes)
    else:
        mask = np.ones((TILE_H, TILE_W), dtype=bool)
    nd, nd_valid = c4_nd(cfg, b, nodata)
    change, chg_valid = c5_temporal(cfg, nd, nd_valid, regs.T)
    tile = c6_tile(change, chg_valid, mask, regs.P, regs.V_min)
    return {"band": b, "nodata": nodata, "mask": mask, "nd": nd,
            "nd_valid": nd_valid, "change": change, "chg_valid": chg_valid,
            "tile": tile}
 