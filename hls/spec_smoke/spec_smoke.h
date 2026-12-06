// spec_smoke.h: top-level signature shared by spec_smoke_top.cpp and spec_smoke_tb.cpp.
#ifndef SPEC_SMOKE_H
#define SPEC_SMOKE_H

#include "hca_spec.h"

typedef hca::CfgLandslide16 C;

void spec_smoke_top(hls::stream<hca::dn_t> &a1, hls::stream<hca::dn_t> &b1,
                    hls::stream<hca::dn_t> &a2, hls::stream<hca::dn_t> &b2,
                    hls::stream<hca::scl_t> &scl,
                    hca::l2a_off_t off1, hca::l2a_off_t off2, const hca::gain_t gain[2][2],
                    hca::clsmask_t inv, C::thr_t T, hca::frac_t P, hca::cnt_t V_min,
                    hca::flag_t *flag, hca::cnt_t *change_count, hca::cnt_t *valid_count);

#endif
