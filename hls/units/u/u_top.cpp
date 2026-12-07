// u_top.cpp: unit top for U (not templated, so the configuration doesn't matter).
#include "units.h"

void u_top(hls::stream<hca::scl_t> &in, hls::stream<hca::scl_t> &out) {
    hca::u_upsample_scl(in, out);
}