// spec_smoke_tb.cpp: C-sim testbench for spec_smoke_top. Not a component test.
// Feeds a tile with known counts and checks the three outputs. Returns 0 on
// pass, non-zero on fail (Vitis reports a non-zero return as a C-sim failure).

#include "hca_spec.h"
#include <cstdio>

using namespace hca;
typedef CfgLandslide16 C;

void spec_smoke_top(hls::stream<dn_t> &a1, hls::stream<dn_t> &b1,
                    hls::stream<dn_t> &a2, hls::stream<dn_t> &b2,
                    hls::stream<scl_t> &scl,
                    l2a_off_t off1, l2a_off_t off2, const gain_t gain[2][2],
                    clsmask_t inv, C::thr_t T, frac_t P, cnt_t V_min,
                    flag_t *flag, cnt_t *change_count, cnt_t *valid_count);

int main() {
    hls::stream<dn_t> a1("a1"), b1("b1"), a2("a2"), b2("b2");
    hls::stream<scl_t> scl("scl");

    // Pattern, by pixel index i:
    // i % 8 == 0 : no-data on t1 (DN = 0 in slot A) -> invalid
    // i % 8 == 1 : cloud on t2 (SCL 9) -> invalid
    // i % 8 == 2 : A > B at t1, A < B at t2 (index drops) -> change
    // otherwise  : A > B on both dates -> valid, no change
    
    long exp_valid = 0, exp_change = 0;
    for (int i = 0; i < TILE_PIX; i++) {
        int k = i % 8;
        a1.write(k == 0 ? 0 : 3000);
        b1.write(1500);
        a2.write(k == 2 ? 1500 : 3000);
        b2.write(k == 2 ? 3000 : 1500);
        scl.write(k == 1 ? SCL_CLOUD_HIGH : SCL_VEGETATION);
        if (k != 0 && k != 1) { exp_valid++; if (k == 2) exp_change++; }
    }

    C::regs_t r;
    landslide_defaults<C>(r);

    flag_t flag; cnt_t cc, vc;
    spec_smoke_top(a1, b1, a2, b2, scl, r.l2a_offset[T1], r.l2a_offset[T2],
                   r.gain, r.invalid_classes, r.T, r.P, r.V_min, &flag, &cc, &vc);

    int fail = 0;
    if ((long)vc != exp_valid)  { printf("FAIL valid_count %u, expected %ld\n", (unsigned)vc, exp_valid); fail = 1; }
    if ((long)cc != exp_change) { printf("FAIL change_count %u, expected %ld\n", (unsigned)cc, exp_change); fail = 1; }
    if (flag != FLAG_CHANGE)    { printf("FAIL flag %u, expected %d\n", (unsigned)flag, FLAG_CHANGE); fail = 1; }
    if (!a1.empty() || !scl.empty()) { printf("FAIL inputs not fully consumed\n"); fail = 1; }

    printf("%s: valid=%u change=%u flag=%u (spec v%d)\n",
           fail ? "SPEC SMOKE FAILED" : "SPEC SMOKE PASSED",
           (unsigned)vc, (unsigned)cc, (unsigned)flag, SPEC_VERSION);
    return fail;
}