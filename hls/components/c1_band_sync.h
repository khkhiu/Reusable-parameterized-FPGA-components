// C1, band stream synchronisation + L2A offset (spec section 7, C1).

#ifndef C1_BAND_SYNC_H
#define C1_BAND_SYNC_H

#include "hca_components.h"

namespace hca {

template <class Cfg>
void c1_band_sync(hls::stream<dn_t> &a_t1, hls::stream<dn_t> &b_t1,
                  hls::stream<dn_t> &a_t2, hls::stream<dn_t> &b_t2,
                  l2a_off_t off_t1, l2a_off_t off_t2,
                  hls::stream<typename Cfg::band_px_t> &out) {
    const l2a_off_t off[2] = {off_t1, off_t2};
c1_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        // Braced initialisers are evaluated left to right, so the read order is fixed.
        const dn_t dn[2][2] = {{a_t1.read(), b_t1.read()}, {a_t2.read(), b_t2.read()}};
        typename Cfg::band_px_t p;
        for (int d = 0; d < 2; d++) {
            p.nodata[d] = (dn[d][SLOT_A] == 0) || (dn[d][SLOT_B] == 0);
            for (int s = 0; s < 2; s++)
                p.b[d][s] = (band_t)((ap_int<18>)dn[d][s] - (ap_int<18>)off[d]);  // exact
        }
        out.write(p);
    }
}

} // namespace hca
#endif