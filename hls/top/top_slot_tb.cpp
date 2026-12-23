// Testbench for the decision-slot variants (top_slot.h). For each case and each set of constants
// the variant can hold:
//   1. the slot alone, C2's output -> <set>_slot.u8, pixel by pixel (C++ only, not the RTL)
//   2. the whole pipeline, raw inputs -> <set>_result.u32 (P, flag, change_count, valid_count)
// Variants with a register or writable weights run all their sets in turn, so a value left from the last tile shows.
#include "unit_tb.h"
#include "slot_mlp.h"
#include "slot_rule.h"
#include "top_slot.h"

using namespace hca;

struct Set { const char *name; int T; const int (*w1)[5]; const int *w2; };
#define RULE(s) {#s, s##_T, 0, 0}
#define MLP(s) {#s, 0, s##_w1, s##_w2}
#if defined(SLOT_r1)
static const Set SETS[] = {RULE(r1)};
#elif defined(SLOT_r3)
static const Set SETS[] = {RULE(r3)};
#elif defined(SLOT_r2)
static const Set SETS[] = {RULE(r1), RULE(r3), RULE(rx1), RULE(rx2)};
#elif defined(SLOT_m1)
static const Set SETS[] = {MLP(m1)};
#elif defined(SLOT_m2)
static const Set SETS[] = {MLP(m2)};
#else
static const Set SETS[] = {MLP(m1), MLP(m2), MLP(mx1), MLP(mx2), MLP(mx3)};
#endif

int main(int argc, char **argv) {
    std::string label = HCA_STR(TOP);
    for (char &ch : label) ch = (char)toupper(ch);
    tb::Run run(argc, argv, label.c_str());
    hls::stream<dn_t> a1("a_t1"), b1("b_t1"), a2("a_t2"), b2("b_t2");
    hls::stream<scl_t> s1("scl_t1"), s2("scl_t2");
    hls::stream<Cfg::band_px_t> band("band");
    hls::stream<Cfg::chg_px_t> chg("chg");
    for (const std::string &c : run.cases()) {
        std::vector<uint16_t> dn[2][2];
        std::vector<uint8_t> scl[2], nodata;
        std::vector<int32_t> c2;
        tb::Regs r;
        if (!run.load(c, "dn_a_t1.u16", dn[0][0], TILE_PIX) || !run.load(c, "dn_b_t1.u16", dn[0][1], TILE_PIX) ||
            !run.load(c, "dn_a_t2.u16", dn[1][0], TILE_PIX) || !run.load(c, "dn_b_t2.u16", dn[1][1], TILE_PIX) ||
            !run.load(c, "scl_t1.u8", scl[0], LR_PIX) || !run.load(c, "scl_t2.u8", scl[1], LR_PIX) ||
            !run.load(c, "c2_band.i32", c2, 4 * TILE_PIX) || !run.load(c, "c1_nodata.u8", nodata, 2 * TILE_PIX) ||
            !run.regs(c, r)) continue;
        gain_t gain[2][2];
        for (int i = 0; i < 4; i++) tb::set_raw(gain[i / 2][i % 2], r.gain[i / 2][i % 2]);

        for (const Set &set : SETS) {
            const std::string name = set.name;
            std::vector<uint8_t> px;
            std::vector<uint32_t> want;
            if (!run.load(c, name + "_slot.u8", px, TILE_PIX) || !run.load(c, name + "_result.u32", want, 4)) continue;
            run.begin(c.substr(0, 18) + " " + name);

            for (int i = 0; i < TILE_PIX; i++) {
                Cfg::band_px_t p;
                for (int k = 0; k < 4; k++) p.b[k / 2][k % 2] = c2[4 * i + k];
                for (int d = 0; d < 2; d++) p.nodata[d] = nodata[2 * i + d];
                band.write(p);
            }
            ap_int<MLP_WIDTH> w[MLP_NW];
            for (int i = 0; set.w1 && i < MLP_NW; i++) w[i] = i < 40 ? set.w1[i / 5][i % 5] : set.w2[i - 40];
            if (set.w1) slot_mlp_writable<Cfg, MLP_WIDTH>(band, w, chg);
            else slot_rule<Cfg>(band, set.T, chg);
            for (int i = 0; i < TILE_PIX; i++) {
                Cfg::chg_px_t q = chg.read();
                run.eq("slot (change + 2 * valid)", i, q.change + 2 * q.valid, px[i]);
            }

            for (int i = 0; i < TILE_PIX; i++) {
                a1.write(dn[0][0][i]); b1.write(dn[0][1][i]);
                a2.write(dn[1][0][i]); b2.write(dn[1][1][i]);
            }
            for (int i = 0; i < LR_PIX; i++) { s1.write(scl[0][i]); s2.write(scl[1][i]); }
            Cfg::thr_t T;
            frac_t P;
            tb::set_raw(T, set.T);
            tb::set_raw(P, want[0]);
            flag_t flag;
            cnt_t cc, vc;
            TOP(a1, b1, a2, b2, s1, s2, r.l2a_offset[T1], r.l2a_offset[T2],
                gain[T1][SLOT_A], gain[T1][SLOT_B], gain[T2][SLOT_A], gain[T2][SLOT_B],
                r.offset[T1][SLOT_A], r.offset[T1][SLOT_B], r.offset[T2][SLOT_A], r.offset[T2][SLOT_B],
                r.invalid_classes,
#if defined(SLOT_r2)
                T,
#elif defined(SLOT_m3)
                w,
#endif
                P, r.V_min, &flag, &cc, &vc);
            run.eq("flag", 0, flag.to_int(), want[1]);
            run.eq("change_count", 0, cc.to_int(), want[2]);
            run.eq("valid_count", 0, vc.to_int(), want[3]);
            printf("    flag=%d change=%d valid=%d\n", flag.to_int(), cc.to_int(), vc.to_int());
            run.end(!a1.empty() || !b1.empty() || !a2.empty() || !b2.empty() || !s1.empty() || !s2.empty());
        }
    }
    return run.finish();
}
