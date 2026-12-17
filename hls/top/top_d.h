// top_d.h: variant D, C without the division. Constants, interface and everything outside the
// per-pixel decision are as in variant C, so C minus D is the cost of the modular interface:
// C4 has to output ND, and that needs a divider.
//
// With s = A + B > 0, and d = A - B limited to [-s, s], "ND(t2) - ND(t1) < -T" becomes
//     s1 * (d2 + T * s2) < d1 * s2
// The limit is C4's clamp to [-1, 1]. ND is never rounded, so D can differ from the spec on
// pixels very close to the threshold. model/variant_d.py works out what D must output and
// counts those pixels.
//
// Two steps, so that each saving is measured on its own:
//   D1  the rule as written above, exact, with nothing narrowed
//   D2  the same rule, with each width cut to what the constants and the rule need
#ifndef TOP_D_H
#define TOP_D_H

#include "units.h"
#include "c3_mask.h"  // scl_ok
#include "fixed_regs.h"

namespace top_d_detail {
using namespace hca;

template <class R> constexpr long l2a(int d) { return d == T1 ? R::l2a_offset_t1 : R::l2a_offset_t2; }
template <class R> constexpr long gain(int d, int s) {
    return d == T1 ? (s == SLOT_A ? R::gain_t1_a : R::gain_t1_b)
                   : (s == SLOT_A ? R::gain_t2_a : R::gain_t2_b);
}
template <class R> constexpr long offset(int d, int s) {
    return d == T1 ? (s == SLOT_A ? R::offset_t1_a : R::offset_t1_b)
                   : (s == SLOT_A ? R::offset_t2_a : R::offset_t2_b);
}

// C1 and C2 for one band value, before C2's saturation.
template <class R>
ap_int<21> harmonised(dn_t dn, int d, int s) {
#pragma HLS INLINE
    band_t x = (band_t)((ap_int<18>)dn - (ap_int<18>)l2a<R>(d));
    ap_int<34> acc = (ap_int<34>)(ap_uint<16>)gain<R>(d, s) * x
                   + (((ap_int<34>)offset<R>(d, s) << 14) + (1 << 13));
    return acc >> 14;
}

// Each rule: change (loss) for one pixel, and whether C4 would call the pixel valid.
template <class R>
struct D1 {
    static bool loss(const dn_t dn[2][2], bool &ok) {
#pragma HLS INLINE
        const int BAND_LO = -(1 << 16), BAND_HI = (1 << 16) - 1, F = Cfg::F_ND;
        ap_int<18> s[2], d[2];
        ok = true;
        for (int t = 0; t < 2; t++) {
#pragma HLS UNROLL
            band_t b[2];
            for (int k = 0; k < 2; k++) {
#pragma HLS UNROLL
                ap_int<21> y = harmonised<R>(dn[t][k], t, k);
                b[k] = (y > BAND_HI) ? (band_t)BAND_HI : (y < BAND_LO) ? (band_t)BAND_LO : (band_t)y;
            }
            ap_int<18> sum = (ap_int<18>)b[SLOT_A] + b[SLOT_B];
            ap_int<18> dif = (ap_int<18>)b[SLOT_A] - b[SLOT_B];
            ap_int<18> neg = -sum;
            s[t] = sum;
            d[t] = (dif > sum) ? sum : (dif < neg) ? neg : dif;
            ok = ok && sum > 0 && dn[t][SLOT_A] != 0 && dn[t][SLOT_B] != 0;
        }
        const ap_uint<F + 1> T = R::T;  // F fractional bits
        ap_int<35> u = ((ap_int<35>)d[T2] << F) + (ap_int<35>)(T * s[T2]);
        ap_int<53> lhs = s[T1] * u;
        ap_int<53> rhs = (ap_int<53>)(d[T1] * s[T2]) << F;
        return lhs < rhs;
    }
};

// Range of C2's output for this register set, which sets the widths in D2.
constexpr long floor_shift14(long v) { return v >= 0 ? v >> 14 : -((-v + (1 << 14) - 1) >> 14); }
template <class R> constexpr long y_at(long dn, int d, int s) {
    return floor_shift14(gain<R>(d, s) * (dn - l2a<R>(d)) + offset<R>(d, s) * (1 << 14) + (1 << 13));
}
constexpr long min2(long a, long b) { return a < b ? a : b; }
constexpr long max2(long a, long b) { return a > b ? a : b; }
template <class R> constexpr long y_min() {
    return min2(min2(y_at<R>(0, 0, 0), y_at<R>(0, 0, 1)), min2(y_at<R>(0, 1, 0), y_at<R>(0, 1, 1)));
}
template <class R> constexpr long y_max() {
    return max2(max2(y_at<R>(65535, 0, 0), y_at<R>(65535, 0, 1)),
                max2(y_at<R>(65535, 1, 0), y_at<R>(65535, 1, 1)));
}
constexpr int signed_bits(long lo, long hi, int w = 1) {  // smallest w with lo, hi in ap_int<w>
    return (lo >= -(1L << (w - 1)) && hi < (1L << (w - 1))) ? w : signed_bits(lo, hi, w + 1);
}

template <class R>
struct D2 {
    static const int UF = 9;  // fractional bits kept in u, so that s1 * u fits one 27 x 18 DSP
    static const int YW = signed_bits(y_min<R>(), y_max<R>());
    static_assert(R::T <= (1 << Cfg::F_ND), "T above 1 doesn't fit u");
    static_assert(Cfg::F_ND >= UF, "D2 needs W_ND >= 11");

    static bool loss(const dn_t dn[2][2], bool &ok) {
#pragma HLS INLINE
        const int F = Cfg::F_ND;
        const bool HIGH = y_max<R>() > 65535;   // can C2 saturate at its upper limit?
        const bool LOW = y_min<R>() < -65534;   // can C2's saturation change the sign of A + B?
        ap_uint<17> s[2];
        ap_int<17> d[2];
        ok = true;
        for (int t = 0; t < 2; t++) {
#pragma HLS UNROLL
            ap_int<YW> y[2], z[2];
            ap_uint<16> p[2];
            for (int k = 0; k < 2; k++) {
#pragma HLS UNROLL
                y[k] = harmonised<R>(dn[t][k], t, k);
                // A negative band makes |A - B| > A + B, where the limit on d gives a ratio of
                // exactly 1 or -1. Setting the band to 0 gives the same ratio.
                p[k] = (y[k] < 0) ? ap_uint<16>(0) : (HIGH && y[k] > 65535) ? ap_uint<16>(65535) : (ap_uint<16>)y[k];
                z[k] = !LOW ? y[k] : (y[k] < -65536) ? ap_int<YW>(-65536) : (y[k] > 65535) ? ap_int<YW>(65535) : y[k];
            }
            s[t] = (ap_uint<17>)p[SLOT_A] + p[SLOT_B];
            d[t] = (ap_int<17>)p[SLOT_A] - (ap_int<17>)p[SLOT_B];
            ap_int<YW + 1> sum = (ap_int<YW + 1>)z[SLOT_A] + z[SLOT_B];
            ok = ok && sum > 0 && dn[t][SLOT_A] != 0 && dn[t][SLOT_B] != 0;
        }
        const ap_uint<F + 1> T = R::T;
        ap_int<F + 18> full = ((ap_int<F + 18>)d[T2] << F) + (ap_int<F + 18>)(T * s[T2]);
        ap_int<18 + UF> u = full >> (F - UF);
        ap_int<36 + UF> lhs = s[T1] * u;
        ap_int<36 + UF> rhs = (ap_int<36 + UF>)(d[T1] * s[T2]) << UF;
        return lhs < rhs;
    }
};

}  // namespace top_d_detail

template <class R, class Rule>
void top_d_impl(hls::stream<hca::dn_t> &a_t1, hls::stream<hca::dn_t> &b_t1,
                hls::stream<hca::dn_t> &a_t2, hls::stream<hca::dn_t> &b_t2,
                hls::stream<hca::scl_t> &scl_t1, hls::stream<hca::scl_t> &scl_t2,
                hca::flag_t *flag, hca::cnt_t *change_count, hca::cnt_t *valid_count) {
#pragma HLS INLINE
    using namespace hca;
    static_assert(Cfg::HARM_EN, "variant D has C2 built in, so it needs HARM_EN = true");
    static_assert(Cfg::DIR == DIR_LOSS, "variant D is written for loss, as in CfgLandslide16");
    const ap_uint<16> inv = R::invalid_classes;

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
        bool clear = c3_detail::scl_ok(k1, inv) && c3_detail::scl_ok(k2, inv);

        // C1, C2, C4 and C5: harmonise, then decide without computing ND.
        bool ok;
        bool change = Rule::loss(dn, ok);

        bool valid = clear && ok;                                                           // C6
        vc += valid;
        cc += (change && valid);
    }

    bool over = ((ap_uint<34>)cc << 16) > (ap_uint<34>)ap_uint<16>(R::P) * vc;
    *flag = (vc < (cnt_t)R::V_min) ? FLAG_INSUFFICIENT : over ? FLAG_CHANGE : FLAG_NO_CHANGE;
    *change_count = cc;
    *valid_count = vc;
}

#define TOP_D_PORTS hls::stream<hca::dn_t> &a_t1, hls::stream<hca::dn_t> &b_t1, \
                    hls::stream<hca::dn_t> &a_t2, hls::stream<hca::dn_t> &b_t2, \
                    hls::stream<hca::scl_t> &scl_t1, hls::stream<hca::scl_t> &scl_t2, \
                    hca::flag_t *flag, hca::cnt_t *change_count, hca::cnt_t *valid_count

template <class R>
void top_d1_impl(TOP_D_PORTS) {
#pragma HLS INLINE
    top_d_impl<R, top_d_detail::D1<R> >(a_t1, b_t1, a_t2, b_t2, scl_t1, scl_t2, flag, change_count, valid_count);
}
template <class R>
void top_d2_impl(TOP_D_PORTS) {
#pragma HLS INLINE
    top_d_impl<R, top_d_detail::D2<R> >(a_t1, b_t1, a_t2, b_t2, scl_t1, scl_t2, flag, change_count, valid_count);
}

void top_d1(TOP_D_PORTS);
void top_d2(TOP_D_PORTS);

#endif
