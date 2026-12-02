// spec_smoke_top.cpp: one-off check that Vitis HLS accepts hca_spec.h v3.
// What it exercises:
// - every inter-stage struct (band_px_t, nd_px_t, chg_px_t, mask_px_t, tile_result_t) on hls::stream inside DATAFLOW;
// - nested types of a template config (typename Cfg::...);
// - delta_t / thr_t / frac_t arithmetic;
// - a const gain_t[2][2] array argument (the C2 signature) on s_axilite;
// - the one-element result stream leaving the dataflow region.

#include "hca_spec.h"

using namespace hca;
typedef CfgLandslide16 C;

static void s_pack(hls::stream<dn_t> &a1, hls::stream<dn_t> &b1,
                   hls::stream<dn_t> &a2, hls::stream<dn_t> &b2,
                   l2a_off_t off1, l2a_off_t off2, const gain_t gain[2][2],
                   hls::stream<C::band_px_t> &out) {
pack_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        dn_t dn[2][2] = {{a1.read(), b1.read()}, {a2.read(), b2.read()}};
        l2a_off_t off[2] = {off1, off2};
        C::band_px_t p;
        for (int d = 0; d < 2; d++) {
            p.nodata[d] = (dn[d][SLOT_A] == 0);
            for (int s = 0; s < 2; s++) {
                ap_int<34> y = gain[d][s].range() * (band_t)((int)dn[d][s] - (int)off[d]);
                p.b[d][s] = (band_t)(y >> 14);
            }
        }
        out.write(p);
    }
}

static void s_nd(hls::stream<C::band_px_t> &in, hls::stream<C::nd_px_t> &out) {
nd_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        C::band_px_t p = in.read();
        C::nd_px_t q;
        for (int d = 0; d < 2; d++) {
            q.nd[d]    = (p.b[d][SLOT_A] > p.b[d][SLOT_B]) ? C::nd_t(0.5) : C::nd_t(-0.5);
            q.valid[d] = !p.nodata[d];
        }
        out.write(q);
    }
}

static void s_chg(hls::stream<C::nd_px_t> &in, C::thr_t T,
                  hls::stream<C::chg_px_t> &out) {
chg_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        C::nd_px_t q = in.read();
        C::delta_t delta = (C::delta_t)q.nd[T2] - (C::delta_t)q.nd[T1];
        C::chg_px_t c;
        c.valid  = q.valid[T1] && q.valid[T2];
        c.change = c.valid && (delta < -(C::delta_t)T);
        out.write(c);
    }
}

static void s_mask(hls::stream<scl_t> &scl, clsmask_t inv,
                   hls::stream<C::mask_px_t> &out) {
mask_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        scl_t k = scl.read();
        C::mask_px_t m;
        m.valid = (k < 12) && !inv[k];
        out.write(m);
    }
}

static void s_tile(hls::stream<C::chg_px_t> &chg, hls::stream<C::mask_px_t> &mask,
                   frac_t P, cnt_t V_min, hls::stream<C::tile_result_t> &res) {
    cnt_t cc = 0, vc = 0;
tile_loop:
    for (int i = 0; i < TILE_PIX; i++) {
#pragma HLS PIPELINE II=1
        C::chg_px_t c = chg.read();
        C::mask_px_t m = mask.read();
        bool v = c.valid && m.valid;
        vc += v;
        cc += (c.change && v);
    }
    C::tile_result_t r;
    r.change_count = cc;
    r.valid_count  = vc;
    ap_uint<34> lhs = (ap_uint<34>)cc << 16;
    ap_uint<34> rhs = (ap_uint<34>)P.range() * vc;
    r.flag = (vc < V_min) ? FLAG_INSUFFICIENT : (lhs > rhs) ? FLAG_CHANGE : FLAG_NO_CHANGE;
    res.write(r);
}

static void spec_smoke_core(hls::stream<dn_t> &a1, hls::stream<dn_t> &b1,
                            hls::stream<dn_t> &a2, hls::stream<dn_t> &b2,
                            hls::stream<scl_t> &scl,
                            l2a_off_t off1, l2a_off_t off2, const gain_t gain[2][2],
                            clsmask_t inv, C::thr_t T, frac_t P, cnt_t V_min,
                            hls::stream<C::tile_result_t> &res) {
#pragma HLS DATAFLOW
    hls::stream<C::band_px_t> s_band("s_band");
    hls::stream<C::nd_px_t>   s_ndv("s_ndv");
    hls::stream<C::chg_px_t>  s_c("s_c");
    hls::stream<C::mask_px_t> s_m("s_m");
#pragma HLS STREAM variable=s_band depth=2
#pragma HLS STREAM variable=s_ndv  depth=2
#pragma HLS STREAM variable=s_c    depth=2
#pragma HLS STREAM variable=s_m    depth=64    
    s_pack(a1, b1, a2, b2, off1, off2, gain, s_band);
    s_nd(s_band, s_ndv);
    s_chg(s_ndv, T, s_c);
    s_mask(scl, inv, s_m);
    s_tile(s_c, s_m, P, V_min, res);
}

void spec_smoke_top(hls::stream<dn_t> &a1, hls::stream<dn_t> &b1,
                    hls::stream<dn_t> &a2, hls::stream<dn_t> &b2,
                    hls::stream<scl_t> &scl,
                    l2a_off_t off1, l2a_off_t off2, const gain_t gain[2][2],
                    clsmask_t inv, C::thr_t T, frac_t P, cnt_t V_min,
                    flag_t *flag, cnt_t *change_count, cnt_t *valid_count) {
#pragma HLS INTERFACE mode=axis port=a1
#pragma HLS INTERFACE mode=axis port=b1
#pragma HLS INTERFACE mode=axis port=a2
#pragma HLS INTERFACE mode=axis port=b2
#pragma HLS INTERFACE mode=axis port=scl
#pragma HLS INTERFACE mode=s_axilite port=off1
#pragma HLS INTERFACE mode=s_axilite port=off2
#pragma HLS INTERFACE mode=s_axilite port=gain
#pragma HLS INTERFACE mode=s_axilite port=inv
#pragma HLS INTERFACE mode=s_axilite port=T
#pragma HLS INTERFACE mode=s_axilite port=P
#pragma HLS INTERFACE mode=s_axilite port=V_min
#pragma HLS INTERFACE mode=s_axilite port=flag
#pragma HLS INTERFACE mode=s_axilite port=change_count
#pragma HLS INTERFACE mode=s_axilite port=valid_count
#pragma HLS INTERFACE mode=s_axilite port=return
    hls::stream<C::tile_result_t> res("res");
#pragma HLS STREAM variable=res depth=2
    spec_smoke_core(a1, b1, a2, b2, scl, off1, off2, gain, inv, T, P, V_min, res);
    C::tile_result_t r = res.read();
    *flag = r.flag;
    *change_count = r.change_count;
    *valid_count = r.valid_count;
}
