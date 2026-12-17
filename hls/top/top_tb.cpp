// Raw inputs (dn_*.u16, scl_*.u8) + registers -> c6_result.u32 (flag, change_count,
// valid_count), through the whole pipeline. Cases run one after another with different
// registers, so state left over from the previous tile shows up as a mismatch.
#include "unit_tb.h"
#include "top_a.h"

using namespace hca;

int main(int argc, char **argv) {
    tb::Run run(argc, argv, "TOP_A");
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
            !run.load(c, "c6_result.u32", want, 3) || !run.regs(c, r)) continue;
        run.begin(c);

        gain_t gain[2][2];
        boff_t offset[2][2];
        for (int d = 0; d < 2; d++)
            for (int s = 0; s < 2; s++) {
                tb::set_raw(gain[d][s], r.gain[d][s]);
                offset[d][s] = r.offset[d][s];
            }
        Cfg::thr_t T;
        frac_t P;
        tb::set_raw(T, r.T);
        tb::set_raw(P, r.P);

        for (int i = 0; i < TILE_PIX; i++) {
            a1.write(dn[0][0][i]); b1.write(dn[0][1][i]);
            a2.write(dn[1][0][i]); b2.write(dn[1][1][i]);
        }
        for (int i = 0; i < LR_PIX; i++) { s1.write(scl[0][i]); s2.write(scl[1][i]); }

        flag_t flag;
        cnt_t cc, vc;
        top_a(a1, b1, a2, b2, s1, s2, r.l2a_offset[T1], r.l2a_offset[T2],
              gain[T1][SLOT_A], gain[T1][SLOT_B], gain[T2][SLOT_A], gain[T2][SLOT_B],
              offset[T1][SLOT_A], offset[T1][SLOT_B], offset[T2][SLOT_A], offset[T2][SLOT_B],
              r.invalid_classes, T, P, r.V_min, &flag, &cc, &vc);

        run.eq("flag", 0, flag.to_int(), want[0]);
        run.eq("change_count", 0, cc.to_int(), want[1]);
        run.eq("valid_count", 0, vc.to_int(), want[2]);
        printf("    flag=%d change=%d valid=%d\n", flag.to_int(), cc.to_int(), vc.to_int());
        run.end(!a1.empty() || !b1.empty() || !a2.empty() || !b2.empty() || !s1.empty() || !s2.empty());
    }
    return run.finish();
}
