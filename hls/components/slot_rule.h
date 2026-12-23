// The threshold rule in the decision slot: C4 and C5 without the division (spec section 7).
#ifndef SLOT_RULE_H
#define SLOT_RULE_H

#include "hca_components.h"

namespace hca {

// T: raw bits of thr_t. The same source serves a constant T and a register.
template <class Cfg>
void slot_rule(hls::stream<typename Cfg::band_px_t> &in, ap_uint<Cfg::W_ND - 1> T,
               hls::stream<typename Cfg::chg_px_t> &out) {
    static_assert(Cfg::DIR == DIR_LOSS, "slot_rule is written for loss");
    const int F = Cfg::F_ND;
slot_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        typename Cfg::band_px_t p = in.read();
        typename Cfg::chg_px_t c;
        ap_int<18> s[2], d[2];
        c.valid = true;
        for (int t = 0; t < 2; t++) {
#pragma HLS UNROLL
            ap_int<18> dif = p.b[t][SLOT_A] - p.b[t][SLOT_B];
            s[t] = p.b[t][SLOT_A] + p.b[t][SLOT_B];
            ap_int<18> neg = -s[t];
            d[t] = (dif > s[t]) ? s[t] : (dif < neg) ? neg : dif;
            c.valid = c.valid && !p.nodata[t] && s[t] > 0;
        }
        ap_int<F + 19> u = ((ap_int<F + 19>)d[T2] << F) + T * s[T2];
        ap_int<F + 37> lhs = s[T1] * u;
        ap_int<F + 37> rhs = (ap_int<F + 37>)(d[T1] * s[T2]) << F;
        c.change = c.valid && lhs < rhs;
        out.write(c);
    }
}

} // namespace hca
#endif
