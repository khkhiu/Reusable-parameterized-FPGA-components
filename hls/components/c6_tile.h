// C6, mask combination, tile accumulation and decision (spec section 7, C6).

#ifndef C6_TILE_H
#define C6_TILE_H

#include "hca_components.h"

namespace hca {

template <class Cfg>
void c6_tile(hls::stream<typename Cfg::chg_px_t> &chg,
             hls::stream<typename Cfg::mask_px_t> &mask,
             frac_t P, cnt_t V_min,
             hls::stream<typename Cfg::tile_result_t> &result) {
    cnt_t cc = 0, vc = 0;
c6_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        typename Cfg::chg_px_t c = chg.read();
        typename Cfg::mask_px_t m = mask.read();  // both streams read every cycle
        bool v = c.valid && m.valid;
        vc += v;
        cc += (c.change && v);
    }
    typename Cfg::tile_result_t r;
    r.change_count = cc;
    r.valid_count = vc;
    bool over = ((ap_uint<34>)cc << 16) > (ap_uint<34>)P.range(15, 0) * vc;
    r.flag = (vc < V_min) ? FLAG_INSUFFICIENT : over ? FLAG_CHANGE : FLAG_NO_CHANGE;
    result.write(r);
}

} // namespace hca
#endif