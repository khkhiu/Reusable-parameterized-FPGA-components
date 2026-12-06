// C5, temporal comparison, index only (spec section 7, C5).

#ifndef C5_TEMPORAL_H
#define C5_TEMPORAL_H

#include "hca_components.h"

namespace hca {

template <class Cfg>
void c5_temporal(hls::stream<typename Cfg::nd_px_t> &in,
                 typename Cfg::thr_t T,
                 hls::stream<typename Cfg::chg_px_t> &out) {
    typedef typename Cfg::delta_t delta_t;
    const delta_t t = T, neg_t = -t;  // both exact in delta_t
c5_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        typename Cfg::nd_px_t q = in.read();
        delta_t delta = (delta_t)q.nd[T2] - (delta_t)q.nd[T1];
        typename Cfg::chg_px_t c;
        c.valid = q.valid[T1] && q.valid[T2];
        c.change = c.valid && (Cfg::DIR == DIR_LOSS ? (delta < neg_t) : (delta > t));
        out.write(c);
    }
}

} // namespace hca
#endif