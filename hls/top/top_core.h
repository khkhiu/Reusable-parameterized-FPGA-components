// top_core.h: C1-C6 connected in one dataflow region. Shared by the top-level variants
// that keep the components separate (A and B), so they differ only in where the registers
// come from.
//
//   bands -> C1 -> C2 -> C4 -> C5 -> C6 -> tile result
//   SCL   -> C3 (with U) -----------^
//
// Build with u_upsample_scl.cpp.
#ifndef TOP_CORE_H
#define TOP_CORE_H

#include "c1_band_sync.h"
#include "c2_harmonise.h"
#include "c3_mask.h"
#include "c4_nd.h"
#include "c5_temporal.h"
#include "c6_tile.h"

namespace hca {
namespace top_detail {

// Stands in for C3 in the minimal pipeline: every pixel is valid. It still reads both SCL
// streams, so the host sends the same data whatever the configuration.
template <class C>
void all_valid_mask(hls::stream<scl_t> &scl_t1, hls::stream<scl_t> &scl_t2,
                    hls::stream<typename C::mask_px_t> &out) {
stub_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        if (i < LR_PIX) {
            (void)scl_t1.read();
            (void)scl_t2.read();
        }
        typename C::mask_px_t m;
        m.valid = true;
        out.write(m);
    }
}

// The dataflow region. A struct, because C2 must not be instantiated when HARM_EN is false
// and a dataflow region can't hold an if. Processes are called directly, with no wrappers,
// to keep the region in HLS's canonical form.
//
// FIFO depths: no stream here forks and rejoins, so any depth is free of deadlock. s_mask is
// deeper because C3 is shorter than C1-C5, and this lets C3 run ahead instead of stalling.
template <class C, bool HARM_EN>
struct Core {
    static void pipeline(hls::stream<dn_t> &a_t1, hls::stream<dn_t> &b_t1,
                         hls::stream<dn_t> &a_t2, hls::stream<dn_t> &b_t2,
                         hls::stream<scl_t> &scl_t1, hls::stream<scl_t> &scl_t2,
                         l2a_off_t l2a_offset_t1, l2a_off_t l2a_offset_t2,
                         const gain_t gain[2][2], const boff_t offset[2][2],
                         clsmask_t invalid_classes, typename C::thr_t T, frac_t P, cnt_t V_min,
                         hls::stream<typename C::tile_result_t> &res) {
#ifdef HCA_STABLE_REGS  // variant A2, see top_a.cpp
#pragma HLS STABLE variable=l2a_offset_t1
#pragma HLS STABLE variable=l2a_offset_t2
#pragma HLS STABLE variable=gain
#pragma HLS STABLE variable=offset
#pragma HLS STABLE variable=invalid_classes
#pragma HLS STABLE variable=T
#pragma HLS STABLE variable=P
#pragma HLS STABLE variable=V_min
#endif
#pragma HLS DATAFLOW
        hls::stream<typename C::band_px_t> s_raw("s_raw");
        hls::stream<typename C::band_px_t> s_band("s_band");
        hls::stream<typename C::nd_px_t> s_nd("s_nd");
        hls::stream<typename C::chg_px_t> s_chg("s_chg");
        hls::stream<typename C::mask_px_t> s_mask("s_mask");
#pragma HLS STREAM variable=s_raw depth=2
#pragma HLS STREAM variable=s_band depth=2
#pragma HLS STREAM variable=s_nd depth=2
#pragma HLS STREAM variable=s_chg depth=2
#pragma HLS STREAM variable=s_mask depth=64
        c1_band_sync<C>(a_t1, b_t1, a_t2, b_t2, l2a_offset_t1, l2a_offset_t2, s_raw);
        c2_harmonise<C>(s_raw, gain, offset, s_band);
        c3_mask<C>(scl_t1, scl_t2, invalid_classes, s_mask);
        c4_nd<C>(s_band, s_nd);
        c5_temporal<C>(s_nd, T, s_chg);
        c6_tile<C>(s_chg, s_mask, P, V_min, res);
    }
};

// Minimal pipeline: no C2, and the all-valid stub in place of C3 (spec section 4).
template <class C>
struct Core<C, false> {
    static_assert(C::W_ND == 16 && C::DIR == DIR_LOSS,
                  "only CfgLandslide16Min is built without C2 and C3; a new configuration "
                  "with HARM_EN = false needs its own Core if it keeps the mask");

    static void pipeline(hls::stream<dn_t> &a_t1, hls::stream<dn_t> &b_t1,
                         hls::stream<dn_t> &a_t2, hls::stream<dn_t> &b_t2,
                         hls::stream<scl_t> &scl_t1, hls::stream<scl_t> &scl_t2,
                         l2a_off_t l2a_offset_t1, l2a_off_t l2a_offset_t2,
                         const gain_t[2][2], const boff_t[2][2],
                         clsmask_t, typename C::thr_t T, frac_t P, cnt_t V_min,
                         hls::stream<typename C::tile_result_t> &res) {
#ifdef HCA_STABLE_REGS  // variant A2, see top_a.cpp
#pragma HLS STABLE variable=l2a_offset_t1
#pragma HLS STABLE variable=l2a_offset_t2
#pragma HLS STABLE variable=T
#pragma HLS STABLE variable=P
#pragma HLS STABLE variable=V_min
#endif
#pragma HLS DATAFLOW
        hls::stream<typename C::band_px_t> s_band("s_band");
        hls::stream<typename C::nd_px_t> s_nd("s_nd");
        hls::stream<typename C::chg_px_t> s_chg("s_chg");
        hls::stream<typename C::mask_px_t> s_mask("s_mask");
#pragma HLS STREAM variable=s_band depth=2
#pragma HLS STREAM variable=s_nd depth=2
#pragma HLS STREAM variable=s_chg depth=2
#pragma HLS STREAM variable=s_mask depth=64
        c1_band_sync<C>(a_t1, b_t1, a_t2, b_t2, l2a_offset_t1, l2a_offset_t2, s_band);
        all_valid_mask<C>(scl_t1, scl_t2, s_mask);
        c4_nd<C>(s_band, s_nd);
        c5_temporal<C>(s_nd, T, s_chg);
        c6_tile<C>(s_chg, s_mask, P, V_min, res);
    }
};

} // namespace top_detail
} // namespace hca

#endif
