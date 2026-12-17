// C2, radiometric harmonisation (spec section 7, C2).

#ifndef C2_HARMONISE_H
#define C2_HARMONISE_H

#include "hca_components.h"

namespace hca {

template <class Cfg>
void c2_harmonise(hls::stream<typename Cfg::band_px_t> &in,
                  const gain_t gain[2][2], const boff_t offset[2][2],
                  hls::stream<typename Cfg::band_px_t> &out) {
    static_assert(Cfg::HARM_EN, "C2 is compiled out of this configuration (HARM_EN = false)");
    const int BAND_LO = -(1 << 16), BAND_HI = (1 << 16) - 1;

    // Copy the registers once, so the loop doesn't re-read the interface every pixel.
    // Unrolled so that each entry has a fixed index: when the registers are constants
    // (variant B), the tool can then build constant multipliers.
    ap_uint<16> g[2][2];
    ap_int<34> o[2][2];
    for (int d = 0; d < 2; d++) {
#pragma HLS UNROLL
        for (int s = 0; s < 2; s++) {
#pragma HLS UNROLL
            g[d][s] = gain[d][s].range(15, 0);
            o[d][s] = ((ap_int<34>)offset[d][s] << 14) + (1 << 13);  // offset and rounding term
        }
    }

c2_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        typename Cfg::band_px_t p = in.read();
        for (int d = 0; d < 2; d++)
            for (int s = 0; s < 2; s++) {
                ap_int<34> acc = (ap_int<34>)g[d][s] * p.b[d][s] + o[d][s];  // exact
                ap_int<21> y = acc >> 14;                                    // floor
                p.b[d][s] = (y > BAND_HI) ? (band_t)BAND_HI
                          : (y < BAND_LO) ? (band_t)BAND_LO : (band_t)y;
            }
        out.write(p);
    }
}

} // namespace hca
#endif