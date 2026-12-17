// Testbench for the variants without runtime registers (B, C, D1 and D2); HCA_VARIANT says which.
// Raw inputs (dn_*.u16, scl_*.u8) -> c6_result.u32 for B and C, which must match the spec.
// D1 and D2 skip ND's rounding, so they have their own expected results, d1_result.u32 and
// d2_result.u32, from model/variant_d.py. Each case runs on the instance built with
// that case's registers. Cases that use FixedRegs go through the synthesised top itself, so
// they are the only ones that reach the RTL in co-simulation.
#include "unit_tb.h"
#include "top_b.h"
#include "top_c.h"
#include "top_d.h"

#ifndef HCA_VARIANT
#define HCA_VARIANT b
#endif
#define JOIN2(a, b) a##b
#define JOIN(a, b) JOIN2(a, b)
#define TOP JOIN(top_, HCA_VARIANT)       // top_b
#define TOP_IMPL JOIN(TOP, _impl)         // top_b_impl

using namespace hca;

template <class R>
bool same_regs(const tb::Regs &r) {
    return r.l2a_offset[T1] == R::l2a_offset_t1 && r.l2a_offset[T2] == R::l2a_offset_t2 &&
           r.gain[T1][SLOT_A] == R::gain_t1_a && r.gain[T1][SLOT_B] == R::gain_t1_b &&
           r.gain[T2][SLOT_A] == R::gain_t2_a && r.gain[T2][SLOT_B] == R::gain_t2_b &&
           r.offset[T1][SLOT_A] == R::offset_t1_a && r.offset[T1][SLOT_B] == R::offset_t1_b &&
           r.offset[T2][SLOT_A] == R::offset_t2_a && r.offset[T2][SLOT_B] == R::offset_t2_b &&
           r.invalid_classes == R::invalid_classes && r.T == R::T && r.P == R::P && r.V_min == R::V_min;
}

int main(int argc, char **argv) {
    std::string label = HCA_STR(TOP);
    for (char &ch : label) ch = (char)toupper(ch);
    const std::string variant = HCA_STR(HCA_VARIANT);
    const std::string expected = variant[0] == 'd' ? variant + "_result.u32" : "c6_result.u32";
    tb::Run run(argc, argv, label.c_str());
    hls::stream<dn_t> a1("a_t1"), b1("b_t1"), a2("a_t2"), b2("b_t2");
    hls::stream<scl_t> s1("scl_t1"), s2("scl_t2");
    for (const std::string &c : run.cases()) {
        std::vector<uint16_t> dn[2][2];
        std::vector<uint8_t> scl[2];
        std::vector<uint32_t> want;
        tb::Regs r;
        if (!run.load(c, "dn_a_t1.u16", dn[0][0], TILE_PIX) || !run.load(c, "dn_b_t1.u16", dn[0][1], TILE_PIX) ||
            !run.load(c, "dn_a_t2.u16", dn[1][0], TILE_PIX) || !run.load(c, "dn_b_t2.u16", dn[1][1], TILE_PIX) ||
            !run.load(c, "scl_t1.u8", scl[0], LR_PIX) || !run.load(c, "scl_t2.u8", scl[1], LR_PIX) ||
            !run.load(c, expected, want, 3) || !run.regs(c, r)) continue;
        run.begin(c);

        for (int i = 0; i < TILE_PIX; i++) {
            a1.write(dn[0][0][i]); b1.write(dn[0][1][i]);
            a2.write(dn[1][0][i]); b2.write(dn[1][1][i]);
        }
        for (int i = 0; i < LR_PIX; i++) { s1.write(scl[0][i]); s2.write(scl[1][i]); }

        flag_t flag = 0;
        cnt_t cc = 0, vc = 0;
        const char *set = 0;
        if (same_regs<FixedRegs>(r)) {
            TOP(a1, b1, a2, b2, s1, s2, &flag, &cc, &vc);
            set = "FixedRegs";
        }
#define TRY_SET(R)                                                          \
        if (!set && same_regs<R>(r)) {                                      \
            TOP_IMPL<R>(a1, b1, a2, b2, s1, s2, &flag, &cc, &vc);           \
            set = #R;                                                       \
        }
        OTHER_REG_SETS(TRY_SET)
#undef TRY_SET
        if (!set) {
            printf("  %-24s FAIL no constants for its registers. Run model/make_fixed_regs.py\n", c.c_str());
            return 1;
        }

        run.eq("flag", 0, flag.to_int(), want[0]);
        run.eq("change_count", 0, cc.to_int(), want[1]);
        run.eq("valid_count", 0, vc.to_int(), want[2]);
        printf("    flag=%d change=%d valid=%d (%s)\n", flag.to_int(), cc.to_int(), vc.to_int(), set);
        run.end(!a1.empty() || !b1.empty() || !a2.empty() || !b2.empty() || !s1.empty() || !s2.empty());
    }
    return run.finish();
}
