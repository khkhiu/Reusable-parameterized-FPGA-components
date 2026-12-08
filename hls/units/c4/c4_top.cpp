#include "units.h"
#include "c4_nd.h"

void c4_top(hls::stream<Cfg::band_px_t> &in, hls::stream<Cfg::nd_px_t> &out) {
    hca::c4_nd<Cfg>(in, out);
}