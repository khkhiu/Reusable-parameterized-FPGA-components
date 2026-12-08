#include "units.h"
#include "c6_tile.h"

void c6_top(hls::stream<Cfg::chg_px_t> &chg, hls::stream<Cfg::mask_px_t> &mask,
            hca::frac_t P, hca::cnt_t V_min, hls::stream<Cfg::tile_result_t> &result) {
    hca::c6_tile<Cfg>(chg, mask, P, V_min, result);
}