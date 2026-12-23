// The 4-8-1 MLP in the decision slot, integers only. Specification: model/slot_mlp.py.
// mlp_pixels is the network. With constant weights (m1, m2) the tools fold them into the logic;
// slot_mlp_writable (m3) feeds the same network from registers.
//
// MLP_MUL_LUT defined: multipliers in LUTs. Otherwise the tools choose.
#ifndef SLOT_MLP_H
#define SLOT_MLP_H

#include "hca_components.h"

namespace hca {

static const int MLP_IN = 4, MLP_HID = 8, MLP_NW = MLP_HID * (MLP_IN + 1) + MLP_HID + 1;  // 49 weights

// One weight times one 10-bit value.
template <int W>
ap_int<W + 11> mlp_mul(ap_int<W> w, ap_uint<10> x) {
#pragma HLS INLINE
    ap_int<W + 11> p = w * x;
#ifdef MLP_MUL_LUT
#pragma HLS BIND_OP variable=p op=mul impl=fabric
#endif
    return p;
}

// w1[j][4] and w2[8] are the biases, weights on the constant 256. Wt: ap_int<W>, or int for constants.
template <class Cfg, int W, class Wt>
void mlp_pixels(hls::stream<typename Cfg::band_px_t> &in, const Wt w1[MLP_HID][MLP_IN + 1],
                const Wt w2[MLP_HID + 1], hls::stream<typename Cfg::chg_px_t> &out) {
#pragma HLS INLINE
slot_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        typename Cfg::band_px_t p = in.read();
        typename Cfg::chg_px_t c;
        ap_uint<10> x[MLP_IN], h[MLP_HID];
        c.valid = true;
        for (int t = 0; t < 2; t++) {
#pragma HLS UNROLL
            ap_int<18> s = p.b[t][SLOT_A] + p.b[t][SLOT_B];
            c.valid = c.valid && !p.nodata[t] && s > 0;
            for (int k = 0; k < 2; k++) {
#pragma HLS UNROLL
                band_t b = p.b[t][k];
                x[2 * t + k] = (b < 0) ? ap_uint<10>(0) : (b > 8191) ? ap_uint<10>(1023) : ap_uint<10>(b >> 3);
            }
        }
        for (int j = 0; j < MLP_HID; j++) {
#pragma HLS UNROLL
            ap_int<W + 13> a = (ap_int<W + 13>)w1[j][MLP_IN] << 8;
            for (int k = 0; k < MLP_IN; k++) {
#pragma HLS UNROLL
                a += mlp_mul<W>(w1[j][k], x[k]);
            }
            ap_int<14> q = a >> (W - 1);  // rounds down
            h[j] = (q < 0) ? ap_uint<10>(0) : (q > 1023) ? ap_uint<10>(1023) : ap_uint<10>(q);
        }
        ap_int<W + 14> y = (ap_int<W + 14>)w2[MLP_HID] << 8;
        for (int j = 0; j < MLP_HID; j++) {
#pragma HLS UNROLL
            y += mlp_mul<W>(w2[j], h[j]);
        }
        c.change = c.valid && y > 0;
        out.write(c);
    }
}

// w: w1 row by row, then w2. At one pixel per clock all 49 are read every cycle, which a memory
// can't do, so they are copied into registers at the start of each tile.
template <class Cfg, int W>
void slot_mlp_writable(hls::stream<typename Cfg::band_px_t> &in, const ap_int<W> w[MLP_NW],
                       hls::stream<typename Cfg::chg_px_t> &out) {
    ap_int<W> w1[MLP_HID][MLP_IN + 1], w2[MLP_HID + 1];
#pragma HLS ARRAY_PARTITION variable=w1 complete dim=0
#pragma HLS ARRAY_PARTITION variable=w2 complete dim=0
    ap_uint<4> j = 0;
    ap_uint<3> k = 0;
load_loop:
    for (int i = 0; i < MLP_NW; i++) {
#pragma HLS PIPELINE II=1
        ap_int<W> v = w[i];
        if (j < MLP_HID) {
            w1[j][k] = v;
            if (k == MLP_IN) { k = 0; j++; }
            else k++;
        } else {
            w2[i - MLP_HID * (MLP_IN + 1)] = v;
        }
    }
    mlp_pixels<Cfg, W>(in, w1, w2, out);
}

} // namespace hca
#endif
