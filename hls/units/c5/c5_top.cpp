#include "units.h"
#include "c5_temporal.h"

void c5_top(hls::stream<Cfg::nd_px_t> &in, Cfg::thr_t T, hls::stream<Cfg::chg_px_t> &out) {
    hca::c5_temporal<Cfg>(in, T, out);
}