// top_a.h: top-level signature of variant A, the parameterized pipeline with every register
// on AXI4-Lite. Shared by top_a.cpp and top_tb.cpp.
//
// The configuration is chosen as in the unit builds (units.h): HCA_CFG names it, and
// HCA_ND_PIPE optionally overrides its divider variant. run_top.tcl sets both.
#ifndef TOP_A_H
#define TOP_A_H

#include "units.h"

// One call processes one tile. The host sends the same six streams for every configuration:
// four band streams of TILE_PIX values and two SCL streams of LR_PIX values. Each needs its
// own source: feeding bands and SCL in turn from one source can deadlock.
//
// C2's gains and offsets are separate arguments, not [date][slot] arrays: HLS keeps an array
// on AXI4-Lite in block RAM, two whole RAMs here for eight 16-bit values.
void top_a(hls::stream<hca::dn_t> &a_t1, hls::stream<hca::dn_t> &b_t1,
           hls::stream<hca::dn_t> &a_t2, hls::stream<hca::dn_t> &b_t2,
           hls::stream<hca::scl_t> &scl_t1, hls::stream<hca::scl_t> &scl_t2,
           hca::l2a_off_t l2a_offset_t1, hca::l2a_off_t l2a_offset_t2,
           hca::gain_t gain_t1_a, hca::gain_t gain_t1_b, hca::gain_t gain_t2_a, hca::gain_t gain_t2_b,
           hca::boff_t offset_t1_a, hca::boff_t offset_t1_b,
           hca::boff_t offset_t2_a, hca::boff_t offset_t2_b,
           hca::clsmask_t invalid_classes, Cfg::thr_t T, hca::frac_t P, hca::cnt_t V_min,
           hca::flag_t *flag, hca::cnt_t *change_count, hca::cnt_t *valid_count);

#endif
