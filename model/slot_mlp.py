"""
The 4-8-1 MLP in the decision slot, integers only: what hls/components/slot_mlp.h must output.

Weights are signed, `width` bits each, 49 in all: w1[8][5] and w2[9]. The last one of each row is the
bias, a weight on the constant 256. For one pixel:

    x[i]  = clip(band, 0, 8191) >> 3               i = t1 A, t1 B, t2 A, t2 B    unsigned, 10 bits
    a[j]  = sum(w1[j][i] * x[i]) + w1[j][4] * 256                                signed, width + 13 bits
    h[j]  = clip(a[j] >> (width - 1), 0, 1023)     >> rounds down                unsigned, 10 bits
    y     = sum(w2[j] * h[j]) + w2[8] * 256                                      signed, width + 14 bits
    change = y > 0
"""

import numpy as np

N_IN, N_HID, BIAS = 4, 8, 256
X_MAX, X_DROP, H_MAX = 8191, 3, 1023

def inputs(band):
    """C2's output band[date][slot][...] -> x[...][5], the constant last"""
    x = np.clip(band, 0, X_MAX) >> X_DROP
    x = np.moveaxis(x.reshape(N_IN, *x.shape[2:]), 0, -1)
    return np.concatenate([x, np.full((*x.shape[:-1], 1), BIAS)], -1)

def output(w1, w2, width, x):
    """y for each pixel"""
    w1, w2, lim = np.asarray(w1, np.int64), np.asarray(w2, np.int64), 1 << (width - 1)
    if w1.shape != (N_HID, N_IN + 1) or w2.shape != (N_HID + 1,):
        raise ValueError("weights must be w1[8][5] and w2[9]")
    if min(w1.min(), w2.min()) < -lim or max(w1.max(), w2.max()) >= lim:
        raise ValueError(f"a weight does not fit {width} bits")
    h = np.clip((x @ w1.T) >> (width - 1), 0, H_MAX)
    return h @ w2[:-1] + w2[-1] * BIAS
