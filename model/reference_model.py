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
 