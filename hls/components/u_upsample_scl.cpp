// u_upsample_scl.cpp: U, 2x nearest-neighbour upsampler for SCL (spec section 7, U).
// out[r][c] = in[r >> 1][c >> 1]. Reads LR_PIX values, writes TILE_PIX values, one per cycle.
//
// Even output rows read a new input value on every even column and store it in a half-row
// line buffer (LR_W entries). Odd output rows replay the line buffer. Fixed at 4 bits
// (scl_t) until reuse case R2 widens it to 16-bit bands.
#include "hca_components.h"

namespace hca {

void u_upsample_scl(hls::stream<scl_t> &in, hls::stream<scl_t> &out) {
    scl_t line[LR_W];
    scl_t cur = 0;
u_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
// A write (even row) and the read of the same entry (next, odd row) are TILE_W
// iterations apart, far deeper than the pipeline, so no carried dependence exists.
#pragma HLS DEPENDENCE variable=line type=inter false
        int r = i / TILE_W, c = i % TILE_W;  // powers of two: bit slices in hardware
        bool even_col = (c % 2) == 0;
        if (r % 2 == 0) {
            if (even_col) {
                cur = in.read();
                line[c / 2] = cur;
            }
        } else if (even_col) {
            cur = line[c / 2];
        }
        out.write(cur);
    }
}

} // namespace hca
