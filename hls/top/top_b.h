// top_b.h: variant B, the same pipeline as variant A with every register a compile-time
// constant. Start, done and the tile result stay on AXI4-Lite, as in A, so the difference
// between the two is the cost of the input registers alone.
//
// fixed_regs.h is generated (model/make_fixed_regs.py) and sits next to the vectors it was
// made from. It holds one struct per register set used by the vectors, plus FixedRegs, the
// set that is synthesised.
#ifndef TOP_B_H
#define TOP_B_H

#include "units.h"
#include "top_core.h"
#include "fixed_regs.h"

// The pipeline with the constants of register set R. A template, so that the testbench can
// check every vector with that vector's own registers in a single build.
template <class R>
void top_b_impl(hls::stream<hca::dn_t> &a_t1, hls::stream<hca::dn_t> &b_t1,
                hls::stream<hca::dn_t> &a_t2, hls::stream<hca::dn_t> &b_t2,
                hls::stream<hca::scl_t> &scl_t1, hls::stream<hca::scl_t> &scl_t2,
                hca::flag_t *flag, hca::cnt_t *change_count, hca::cnt_t *valid_count) {
#pragma HLS INLINE
    // R holds raw integers. Dividing by 2^(fractional bits) is exact, so no bit is lost.
    static const hca::gain_t gain[2][2] = {{R::gain_t1_a / 16384.0, R::gain_t1_b / 16384.0},
                                           {R::gain_t2_a / 16384.0, R::gain_t2_b / 16384.0}};
    static const hca::boff_t offset[2][2] = {{R::offset_t1_a, R::offset_t1_b},
                                             {R::offset_t2_a, R::offset_t2_b}};
    const Cfg::thr_t T = R::T / (double)(1 << Cfg::F_ND);
    const hca::frac_t P = R::P / 65536.0;

    hls::stream<Cfg::tile_result_t> res("res");
#pragma HLS STREAM variable=res depth=2
    hca::top_detail::Core<Cfg, Cfg::HARM_EN>::pipeline(
        a_t1, b_t1, a_t2, b_t2, scl_t1, scl_t2, R::l2a_offset_t1, R::l2a_offset_t2,
        gain, offset, R::invalid_classes, T, P, R::V_min, res);
    Cfg::tile_result_t r = res.read();
    *flag = r.flag;
    *change_count = r.change_count;
    *valid_count = r.valid_count;
}

void top_b(hls::stream<hca::dn_t> &a_t1, hls::stream<hca::dn_t> &b_t1,
           hls::stream<hca::dn_t> &a_t2, hls::stream<hca::dn_t> &b_t2,
           hls::stream<hca::scl_t> &scl_t1, hls::stream<hca::scl_t> &scl_t2,
           hca::flag_t *flag, hca::cnt_t *change_count, hca::cnt_t *valid_count);

#endif
