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

                    static void fill_tile(int tile,
                      hls::stream<dn_t> &a1, hls::stream<dn_t> &b1,
                      hls::stream<dn_t> &a2, hls::stream<dn_t> &b2,
                      hls::stream<scl_t> &scl,
                      long &exp_valid, long &exp_change, int &exp_flag) {
    exp_valid = 0;
    exp_change = 0;
    for (int i = 0; i < TILE_PIX; i++) {
        bool nodata = false, cloud = false, drop = false;
        if (tile == 0) {
            int k = i % 8;
            nodata = (k == 0);
            cloud  = (k == 1);
            drop   = (k == 2);
        } else {
            cloud  = (i % 2 == 0);
        }
        a1.write(nodata ? 0 : 3000);
        b1.write(1500);
        a2.write(drop ? 1500 : 3000);
        b2.write(drop ? 3000 : 1500);
        scl.write(cloud ? SCL_CLOUD_HIGH : SCL_VEGETATION);
        if (!nodata && !cloud) {
            exp_valid++;
            if (drop) exp_change++;
        }
    }
    exp_flag = (tile == 0) ? FLAG_CHANGE : FLAG_NO_CHANGE;
}

int main() {
    hls::stream<dn_t> a1("a1"), b1("b1"), a2("a2"), b2("b2");
    hls::stream<scl_t> scl("scl");

    C::regs_t r;
    landslide_defaults<C>(r);

    int fail = 0;
    for (int tile = 0; tile < 2; tile++) {
        long exp_valid, exp_change;
        int exp_flag;
        fill_tile(tile, a1, b1, a2, b2, scl, exp_valid, exp_change, exp_flag);

        flag_t flag; cnt_t cc, vc;
        spec_smoke_top(a1, b1, a2, b2, scl, r.l2a_offset[T1], r.l2a_offset[T2],
                       r.gain, r.invalid_classes, r.T, r.P, r.V_min, &flag, &cc, &vc);

        int tfail = 0;
        if ((long)vc != exp_valid)  { printf("tile %d FAIL valid_count %u, expected %ld\n", tile, (unsigned)vc, exp_valid); tfail = 1; }
        if ((long)cc != exp_change) { printf("tile %d FAIL change_count %u, expected %ld\n", tile, (unsigned)cc, exp_change); tfail = 1; }
        if ((int)flag != exp_flag)  { printf("tile %d FAIL flag %u, expected %d\n", tile, (unsigned)flag, exp_flag); tfail = 1; }
        if (!a1.empty() || !b1.empty() || !a2.empty() || !b2.empty() || !scl.empty()) {
            printf("tile %d FAIL inputs not fully consumed\n", tile); tfail = 1;
        }
        printf("tile %d %s: valid=%u change=%u flag=%u\n", tile, tfail ? "FAIL" : "ok",
               (unsigned)vc, (unsigned)cc, (unsigned)flag);
        fail |= tfail;
    }

    printf("%s (spec v%d, 2 tiles)\n", fail ? "SPEC SMOKE FAILED" : "SPEC SMOKE PASSED", SPEC_VERSION);
    return fail;
}