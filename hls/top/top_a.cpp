// top_a.cpp: variant A. The pipeline in top_core.h with every register on AXI4-Lite.
// With HCA_STABLE_REGS it is variant A2: the same design, but HLS is told that the registers
// don't change while a tile runs, so it needs no copies of them. The host must keep to that.
#include "top_a.h"
#include "top_core.h"

void top_a(hls::stream<hca::dn_t> &a_t1, hls::stream<hca::dn_t> &b_t1,
           hls::stream<hca::dn_t> &a_t2, hls::stream<hca::dn_t> &b_t2,
           hls::stream<hca::scl_t> &scl_t1, hls::stream<hca::scl_t> &scl_t2,
           hca::l2a_off_t l2a_offset_t1, hca::l2a_off_t l2a_offset_t2,
           hca::gain_t gain_t1_a, hca::gain_t gain_t1_b, hca::gain_t gain_t2_a, hca::gain_t gain_t2_b,
           hca::boff_t offset_t1_a, hca::boff_t offset_t1_b,
           hca::boff_t offset_t2_a, hca::boff_t offset_t2_b,
           hca::clsmask_t invalid_classes, Cfg::thr_t T, hca::frac_t P, hca::cnt_t V_min,
           hca::flag_t *flag, hca::cnt_t *change_count, hca::cnt_t *valid_count) {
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
#pragma HLS INTERFACE mode=s_axilite port=T
#pragma HLS INTERFACE mode=s_axilite port=P
#pragma HLS INTERFACE mode=s_axilite port=V_min
#ifdef HCA_STABLE_REGS
#pragma HLS INTERFACE mode=ap_stable port=l2a_offset_t1
#pragma HLS INTERFACE mode=ap_stable port=l2a_offset_t2
#pragma HLS INTERFACE mode=ap_stable port=gain_t1_a
#pragma HLS INTERFACE mode=ap_stable port=gain_t1_b
#pragma HLS INTERFACE mode=ap_stable port=gain_t2_a
#pragma HLS INTERFACE mode=ap_stable port=gain_t2_b
#pragma HLS INTERFACE mode=ap_stable port=offset_t1_a
#pragma HLS INTERFACE mode=ap_stable port=offset_t1_b
#pragma HLS INTERFACE mode=ap_stable port=offset_t2_a
#pragma HLS INTERFACE mode=ap_stable port=offset_t2_b
#pragma HLS INTERFACE mode=ap_stable port=invalid_classes
#pragma HLS INTERFACE mode=ap_stable port=T
#pragma HLS INTERFACE mode=ap_stable port=P
#pragma HLS INTERFACE mode=ap_stable port=V_min
#endif
#pragma HLS INTERFACE mode=s_axilite port=flag
#pragma HLS INTERFACE mode=s_axilite port=change_count
#pragma HLS INTERFACE mode=s_axilite port=valid_count
#pragma HLS INTERFACE mode=s_axilite port=return
    const hca::gain_t gain[2][2] = {{gain_t1_a, gain_t1_b}, {gain_t2_a, gain_t2_b}};
    const hca::boff_t offset[2][2] = {{offset_t1_a, offset_t1_b}, {offset_t2_a, offset_t2_b}};
#pragma HLS ARRAY_PARTITION variable=gain complete dim=0
#pragma HLS ARRAY_PARTITION variable=offset complete dim=0

    // The result leaves the dataflow region as a stream and is unpacked here, outside it.
    hls::stream<Cfg::tile_result_t> res("res");
#pragma HLS STREAM variable=res depth=2
    hca::top_detail::Core<Cfg, Cfg::HARM_EN>::pipeline(
        a_t1, b_t1, a_t2, b_t2, scl_t1, scl_t2, l2a_offset_t1, l2a_offset_t2,
        gain, offset, invalid_classes, T, P, V_min, res);
    Cfg::tile_result_t r = res.read();
    *flag = r.flag;
    *change_count = r.change_count;
    *valid_count = r.valid_count;
}
