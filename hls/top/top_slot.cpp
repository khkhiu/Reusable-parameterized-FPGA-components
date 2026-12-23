// top_slot.cpp: see top_slot.h. FIFO depths and interfaces as in variant A.
#include "top_slot.h"
#include "c1_band_sync.h"
#include "c2_harmonise.h"
#include "c3_mask.h"
#include "c6_tile.h"
#include "slot_mlp.h"
#include "slot_rule.h"

using namespace hca;

typedef hls::stream<Cfg::band_px_t> BandStream;
typedef hls::stream<Cfg::chg_px_t> ChgStream;

// SLOT_ARG: what the top passes in (worked out outside the dataflow region), SLOT_PARAM: how the
// region receives it, SLOT: the slot itself.
#if defined(SLOT_r1) || defined(SLOT_r2) || defined(SLOT_r3)
#if defined(SLOT_r1)
#define SLOT_ARG r1_T,
#elif defined(SLOT_r2)
#define SLOT_ARG T.range(),
#else
#define SLOT_ARG r3_T,
#endif
#define SLOT_PARAM ap_uint<Cfg::W_ND - 1> T,
#define SLOT(in, out) slot_rule<Cfg>(in, T, out)
#elif defined(SLOT_m3)
#define SLOT_ARG w,
#define SLOT_PARAM const ap_int<MLP_WIDTH> w[MLP_NW],
#define SLOT(in, out) slot_mlp_writable<Cfg, MLP_WIDTH>(in, w, out)
#elif defined(SLOT_m1) || defined(SLOT_m2)
static void slot_mlp_fixed(BandStream &in, ChgStream &out) {
#if defined(SLOT_m1)
    mlp_pixels<Cfg, MLP_WIDTH>(in, m1_w1, m1_w2, out);
#else
    mlp_pixels<Cfg, MLP_WIDTH>(in, m2_w1, m2_w2, out);
#endif
}
#define SLOT_ARG
#define SLOT_PARAM
#define SLOT(in, out) slot_mlp_fixed(in, out)
#else
#error "define SLOT_r1, SLOT_r2, SLOT_r3, SLOT_m1, SLOT_m2 or SLOT_m3"
#endif

static void pipeline(hls::stream<dn_t> &a_t1, hls::stream<dn_t> &b_t1,
                     hls::stream<dn_t> &a_t2, hls::stream<dn_t> &b_t2,
                     hls::stream<scl_t> &scl_t1, hls::stream<scl_t> &scl_t2,
                     l2a_off_t l2a_offset_t1, l2a_off_t l2a_offset_t2,
                     const gain_t gain[2][2], const boff_t offset[2][2],
                     clsmask_t invalid_classes, SLOT_PARAM frac_t P, cnt_t V_min,
                     hls::stream<Cfg::tile_result_t> &res) {
#pragma HLS DATAFLOW
    BandStream s_raw("s_raw"), s_band("s_band");
    ChgStream s_chg("s_chg");
    hls::stream<Cfg::mask_px_t> s_mask("s_mask");
#pragma HLS STREAM variable=s_raw depth=2
#pragma HLS STREAM variable=s_band depth=2
#pragma HLS STREAM variable=s_chg depth=2
#pragma HLS STREAM variable=s_mask depth=64
    c1_band_sync<Cfg>(a_t1, b_t1, a_t2, b_t2, l2a_offset_t1, l2a_offset_t2, s_raw);
    c2_harmonise<Cfg>(s_raw, gain, offset, s_band);
    c3_mask<Cfg>(scl_t1, scl_t2, invalid_classes, s_mask);
    SLOT(s_band, s_chg);
    c6_tile<Cfg>(s_chg, s_mask, P, V_min, res);
}

void TOP(hls::stream<dn_t> &a_t1, hls::stream<dn_t> &b_t1,
         hls::stream<dn_t> &a_t2, hls::stream<dn_t> &b_t2,
         hls::stream<scl_t> &scl_t1, hls::stream<scl_t> &scl_t2,
         l2a_off_t l2a_offset_t1, l2a_off_t l2a_offset_t2,
         gain_t gain_t1_a, gain_t gain_t1_b, gain_t gain_t2_a, gain_t gain_t2_b,
         boff_t offset_t1_a, boff_t offset_t1_b, boff_t offset_t2_a, boff_t offset_t2_b,
         clsmask_t invalid_classes, SLOT_PORT frac_t P, cnt_t V_min,
         flag_t *flag, cnt_t *change_count, cnt_t *valid_count) {
#pragma HLS INTERFACE mode=axis port=a_t1
#pragma HLS INTERFACE mode=axis port=b_t1
#pragma HLS INTERFACE mode=axis port=a_t2
#pragma HLS INTERFACE mode=axis port=b_t2
#pragma HLS INTERFACE mode=axis port=scl_t1
#pragma HLS INTERFACE mode=axis port=scl_t2
#pragma HLS INTERFACE mode=s_axilite port=l2a_offset_t1
#pragma HLS INTERFACE mode=s_axilite port=l2a_offset_t2
#pragma HLS INTERFACE mode=s_axilite port=gain_t1_a
#pragma HLS INTERFACE mode=s_axilite port=gain_t1_b
#pragma HLS INTERFACE mode=s_axilite port=gain_t2_a
#pragma HLS INTERFACE mode=s_axilite port=gain_t2_b
#pragma HLS INTERFACE mode=s_axilite port=offset_t1_a
#pragma HLS INTERFACE mode=s_axilite port=offset_t1_b
#pragma HLS INTERFACE mode=s_axilite port=offset_t2_a
#pragma HLS INTERFACE mode=s_axilite port=offset_t2_b
#pragma HLS INTERFACE mode=s_axilite port=invalid_classes
#if defined(SLOT_r2)
#pragma HLS INTERFACE mode=s_axilite port=T
#elif defined(SLOT_m3)
#pragma HLS INTERFACE mode=s_axilite port=w
#endif
#pragma HLS INTERFACE mode=s_axilite port=P
#pragma HLS INTERFACE mode=s_axilite port=V_min
#pragma HLS INTERFACE mode=s_axilite port=flag
#pragma HLS INTERFACE mode=s_axilite port=change_count
#pragma HLS INTERFACE mode=s_axilite port=valid_count
#pragma HLS INTERFACE mode=s_axilite port=return
    const gain_t gain[2][2] = {{gain_t1_a, gain_t1_b}, {gain_t2_a, gain_t2_b}};
    const boff_t offset[2][2] = {{offset_t1_a, offset_t1_b}, {offset_t2_a, offset_t2_b}};
#pragma HLS ARRAY_PARTITION variable=gain complete dim=0
#pragma HLS ARRAY_PARTITION variable=offset complete dim=0

    hls::stream<Cfg::tile_result_t> res("res");
#pragma HLS STREAM variable=res depth=2
    pipeline(a_t1, b_t1, a_t2, b_t2, scl_t1, scl_t2, l2a_offset_t1, l2a_offset_t2,
             gain, offset, invalid_classes, SLOT_ARG P, V_min, res);
    Cfg::tile_result_t r = res.read();
    *flag = r.flag;
    *change_count = r.change_count;
    *valid_count = r.valid_count;
}
