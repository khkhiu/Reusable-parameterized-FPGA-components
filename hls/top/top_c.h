// top_c.h: variant C, C1-C6 fused into one pipelined loop. Constants and interface are as in
// variant B, so the difference between the two is the cost of the component boundaries: the
// streams between components, and each component's own loop and handshake.
//
// The arithmetic is the components' own, step by step, at the same widths and with the same
// divider. Nothing is simplified or narrowed here; that belongs to variant D.
#ifndef TOP_C_H
#define TOP_C_H

#include "units.h"
#include "c3_mask.h"  // scl_ok
#include "c4_nd.h"    // nd_one
#include "fixed_regs.h"

template <class R>
void top_c_impl(hls::stream<hca::dn_t> &a_t1, hls::stream<hca::dn_t> &b_t1,
                hls::stream<hca::dn_t> &a_t2, hls::stream<hca::dn_t> &b_t2,
                hls::stream<hca::scl_t> &scl_t1, hls::stream<hca::scl_t> &scl_t2,
                hca::flag_t *flag, hca::cnt_t *change_count, hca::cnt_t *valid_count) {
#pragma HLS INLINE
    using namespace hca;
    static_assert(Cfg::HARM_EN, "variant C has C2 built in, so it needs HARM_EN = true");
    const int BAND_LO = -(1 << 16), BAND_HI = (1 << 16) - 1;

    // Register set R as constants, in the form each step uses.
    const l2a_off_t l2a[2] = {R::l2a_offset_t1, R::l2a_offset_t2};
    const ap_uint<16> g[2][2] = {{R::gain_t1_a, R::gain_t1_b}, {R::gain_t2_a, R::gain_t2_b}};
    const boff_t off[2][2] = {{R::offset_t1_a, R::offset_t1_b}, {R::offset_t2_a, R::offset_t2_b}};
    const ap_uint<16> inv = R::invalid_classes;
    const Cfg::thr_t T = R::T / (double)(1 << Cfg::F_ND);  // exact
    const Cfg::delta_t t = T, neg_t = -t;

    ap_uint<8> line[LR_W];  // half a row of SCL, t1 in the low bits and t2 in the high bits
    scl_t k1 = 0, k2 = 0;
    cnt_t cc = 0, vc = 0;

tile_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
// As in u_upsample_scl.cpp: an entry's write and its read are TILE_W iterations apart.
#pragma HLS DEPENDENCE variable=line type=inter false
        // C1: one pixel of every band. Braced initialisers fix the read order.
        const dn_t dn[2][2] = {{a_t1.read(), b_t1.read()}, {a_t2.read(), b_t2.read()}};

        // U and C3: even rows read new SCL values and store them, odd rows replay them.
        const int r = i / TILE_W, c = i % TILE_W;
        if (c % 2 == 0) {
            if (r % 2 == 0) {
                k1 = scl_t1.read();
                k2 = scl_t2.read();
                line[c / 2] = (k2, k1);
            } else {
                ap_uint<8> both = line[c / 2];
                k1 = both.range(3, 0);
                k2 = both.range(7, 4);
            }
        }
        bool valid = c3_detail::scl_ok(k1, inv) && c3_detail::scl_ok(k2, inv);

        Cfg::nd_t nd[2];
        for (int d = 0; d < 2; d++) {
            band_t b[2];
            for (int s = 0; s < 2; s++) {
                band_t x = (band_t)((ap_int<18>)dn[d][s] - (ap_int<18>)l2a[d]);             // C1
                ap_int<34> acc = (ap_int<34>)g[d][s] * x
                               + (((ap_int<34>)off[d][s] << 14) + (1 << 13));               // C2
                ap_int<21> y = acc >> 14;
                b[s] = (y > BAND_HI) ? (band_t)BAND_HI : (y < BAND_LO) ? (band_t)BAND_LO : (band_t)y;
            }
            bool nodata = (dn[d][SLOT_A] == 0) || (dn[d][SLOT_B] == 0);
            bool nd_ok;
            c4_detail::nd_one<Cfg>(b[SLOT_A], b[SLOT_B], nodata, nd[d], nd_ok);             // C4
            valid = valid && nd_ok;
        }

        Cfg::delta_t delta = (Cfg::delta_t)nd[T2] - (Cfg::delta_t)nd[T1];                   // C5
        bool change = (Cfg::DIR == DIR_LOSS) ? (delta < neg_t) : (delta > t);
        vc += valid;                                                                        // C6
        cc += (change && valid);
    }

    bool over = ((ap_uint<34>)cc << 16) > (ap_uint<34>)ap_uint<16>(R::P) * vc;
    *flag = (vc < (cnt_t)R::V_min) ? FLAG_INSUFFICIENT : over ? FLAG_CHANGE : FLAG_NO_CHANGE;
    *change_count = cc;
    *valid_count = vc;
}

void top_c(hls::stream<hca::dn_t> &a_t1, hls::stream<hca::dn_t> &b_t1,
           hls::stream<hca::dn_t> &a_t2, hls::stream<hca::dn_t> &b_t2,
           hls::stream<hca::scl_t> &scl_t1, hls::stream<hca::scl_t> &scl_t2,
           hca::flag_t *flag, hca::cnt_t *change_count, hca::cnt_t *valid_count);

#endif
