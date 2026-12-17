// top_d1.cpp: variant D1, synthesised with the constants in FixedRegs (see top_d.h).
#include "top_d.h"

void top_d1(hls::stream<hca::dn_t> &a_t1, hls::stream<hca::dn_t> &b_t1,
            hls::stream<hca::dn_t> &a_t2, hls::stream<hca::dn_t> &b_t2,
            hls::stream<hca::scl_t> &scl_t1, hls::stream<hca::scl_t> &scl_t2,
            hca::flag_t *flag, hca::cnt_t *change_count, hca::cnt_t *valid_count) {
#pragma HLS INTERFACE mode=axis port=a_t1
#pragma HLS INTERFACE mode=axis port=b_t1
#pragma HLS INTERFACE mode=axis port=a_t2
#pragma HLS INTERFACE mode=axis port=b_t2
#pragma HLS INTERFACE mode=axis port=scl_t1
#pragma HLS INTERFACE mode=axis port=scl_t2
#pragma HLS INTERFACE mode=s_axilite port=flag
#pragma HLS INTERFACE mode=s_axilite port=change_count
#pragma HLS INTERFACE mode=s_axilite port=valid_count
#pragma HLS INTERFACE mode=s_axilite port=return
    top_d1_impl<FixedRegs>(a_t1, b_t1, a_t2, b_t2, scl_t1, scl_t2,
                           flag, change_count, valid_count);
}
