// C4, normalised difference for both dates (spec section 7, C4).

#ifndef C4_ND_H
#define C4_ND_H

#include "hca_components.h"

namespace hca {
namespace c4_detail {

// floor(num / den) for num < den * 2^(F+1), as F + 1 quotient bits. ND_PIPE picks the
// hardware; all three give the same result:
//   0  the tool's own divider, which works out every bit of num / den (33 steps at W_ND = 16)
//   1  F + 1 steps, each on the full-width remainder
//   2  F + 1 steps on a 19-bit remainder, which is all a quotient this short needs
template <class Cfg>
ap_uint<Cfg::F_ND + 1> divide(ap_uint<Cfg::F_ND + 19> num, ap_uint<18> den) {
    const int F = Cfg::F_ND, NW = F + 19;
    if (Cfg::ND_PIPE == 0)
        return num / den;
    ap_uint<F + 1> q = 0;
    if (Cfg::ND_PIPE == 2) {
        ap_uint<18> r = num >> (F + 1);  // less than den, because the quotient fits F + 1 bits
c4_div_short:
        for (int k = F; k >= 0; k--) {
#pragma HLS UNROLL
            ap_uint<19> t = ((ap_uint<19>)r << 1) | (ap_uint<19>)num[k];
            if (t >= den) {
                t -= den;
                q[k] = 1;
            }
            r = t;
        }
        return q;
    }
    ap_uint<NW> rem = num;
c4_div:
    for (int k = F; k >= 0; k--) {
#pragma HLS UNROLL
        ap_uint<NW> t = (ap_uint<NW>)den << k;
        if (rem >= t) {
            rem -= t;
            q[k] = 1;
        }
    }
    return q;
}

template <class Cfg>
void nd_one(band_t a, band_t b, bool nodata, typename Cfg::nd_t &nd, bool &valid) {
    const int F = Cfg::F_ND, W = Cfg::W_ND;
    const ap_uint<F + 1> ONE = ap_uint<F + 1>(1) << F;

    ap_int<18> s = (ap_int<18>)a + b, dlt = (ap_int<18>)a - b;
    valid = !nodata && (s > 0);
    ap_uint<17> adl = (dlt < 0) ? (ap_uint<17>)(-dlt) : (ap_uint<17>)dlt;  // |dlt| <= 131071
    ap_uint<17> us = valid ? (ap_uint<17>)s : ap_uint<17>(1);              // no divide by 0

    ap_uint<F + 19> num = ((ap_uint<F + 19>)adl << (F + 1)) + us;
    ap_uint<18> den = (ap_uint<18>)us << 1;
    ap_uint<F + 1> mag = (adl >= us) ? ONE : divide<Cfg>(num, den);

    ap_int<W> raw = 0;
    if (valid)
        raw = (dlt < 0) ? (ap_int<W>)(-(ap_int<W + 1>)mag) : (ap_int<W>)mag;
    nd.range(W - 1, 0) = raw;
}

} // namespace c4_detail

template <class Cfg>
void c4_nd(hls::stream<typename Cfg::band_px_t> &in,
           hls::stream<typename Cfg::nd_px_t> &out) {
c4_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        typename Cfg::band_px_t p = in.read();
        typename Cfg::nd_px_t q;
        for (int d = 0; d < 2; d++)
            c4_detail::nd_one<Cfg>(p.b[d][SLOT_A], p.b[d][SLOT_B], p.nodata[d], q.nd[d], q.valid[d]);
        out.write(q);
    }
}

} // namespace hca
#endif