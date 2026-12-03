"""
Bit-accurate Python model of the HCA pipeline.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import IntEnum
import numpy as np
import math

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
 