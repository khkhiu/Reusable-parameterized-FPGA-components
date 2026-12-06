// C3, validity / cloud mask (spec section 7, C3).

#ifndef C3_MASK_H
#define C3_MASK_H

#include "hca_components.h"

namespace hca {
namespace c3_detail {

inline bool scl_ok(scl_t k, ap_uint<16> inv) {  // inv widened so k up to 15 indexes safely
    return (k <= 11) && !inv[k];
}

template <class Cfg>
void combine(hls::stream<scl_t> &k_t1, hls::stream<scl_t> &k_t2, clsmask_t invalid_classes,
             hls::stream<typename Cfg::mask_px_t> &out) {
    const ap_uint<16> inv = invalid_classes;
c3_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        scl_t k1 = k_t1.read(), k2 = k_t2.read();  // read both every cycle
        typename Cfg::mask_px_t m;
        m.valid = scl_ok(k1, inv) && scl_ok(k2, inv);
        out.write(m);
    }
}

} // namespace c3_detail

template <class Cfg>
void c3_mask(hls::stream<scl_t> &scl_t1, hls::stream<scl_t> &scl_t2,
             clsmask_t invalid_classes,
             hls::stream<typename Cfg::mask_px_t> &out) {
#pragma HLS DATAFLOW
    hls::stream<scl_t> k_t1("c3_k_t1"), k_t2("c3_k_t2");
    u_upsample_scl(scl_t1, k_t1);
    u_upsample_scl(scl_t2, k_t2);
    c3_detail::combine<Cfg>(k_t1, k_t2, invalid_classes, out);
}

} // namespace hca
#endif