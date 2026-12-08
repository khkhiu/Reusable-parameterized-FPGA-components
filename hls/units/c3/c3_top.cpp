// build with u_upsample_scl.cpp.
#include "units.h"
#include "c3_mask.h"

void c3_top(hls::stream<hca::scl_t> &scl_t1, hls::stream<hca::scl_t> &scl_t2,
            hca::clsmask_t invalid_classes, hls::stream<Cfg::mask_px_t> &out) {
    hca::c3_mask<Cfg>(scl_t1, scl_t2, invalid_classes, out);
}