// spec_smoke_tb.cpp: C-sim testbench for spec_smoke_top (not a component test). Feeds two
// tiles with known counts; returns non-zero on failure, which Vitis reports as a C-sim fail.
#include "spec_smoke.h"
#include <cstdio>

using namespace hca;

struct Expect { long valid = 0, change = 0; int flag; };

// Tile 0: per 8 pixels, one no-data, one cloud, one NDVI drop (CHANGE). Tile 1: every other pixel cloud.
static Expect fill_tile(int tile, hls::stream<dn_t> &a1, hls::stream<dn_t> &b1,
                        hls::stream<dn_t> &a2, hls::stream<dn_t> &b2, hls::stream<scl_t> &scl) {
    Expect e;
    e.flag = tile == 0 ? FLAG_CHANGE : FLAG_NO_CHANGE;
    for (int i = 0; i < TILE_PIX; i++) {
        int k = i % 8;
        bool nodata = tile == 0 && k == 0, drop = tile == 0 && k == 2;
        bool cloud = tile == 0 ? k == 1 : i % 2 == 0;
        a1.write(nodata ? 0 : 3000);
        b1.write(1500);
        a2.write(drop ? 1500 : 3000);
        b2.write(drop ? 3000 : 1500);
        scl.write(cloud ? SCL_CLOUD_HIGH : SCL_VEGETATION);
        if (!nodata && !cloud) { e.valid++; e.change += drop; }
    }
    return e;
}

static int check(int tile, const char *what, long got, long want) {
    if (got == want) return 0;
    printf("tile %d FAIL %s %ld, expected %ld\n", tile, what, got, want);
    return 1;
}

int main() {
    hls::stream<dn_t> a1("a1"), b1("b1"), a2("a2"), b2("b2");
    hls::stream<scl_t> scl("scl");
    C::regs_t r;
    landslide_defaults<C>(r);

    int fail = 0;
    for (int tile = 0; tile < 2; tile++) {
        Expect e = fill_tile(tile, a1, b1, a2, b2, scl);
        flag_t flag; cnt_t cc, vc;
        spec_smoke_top(a1, b1, a2, b2, scl, r.l2a_offset[T1], r.l2a_offset[T2], r.gain,
                       r.invalid_classes, r.T, r.P, r.V_min, &flag, &cc, &vc);
        int tfail = check(tile, "valid_count", vc, e.valid) | check(tile, "change_count", cc, e.change)
                  | check(tile, "flag", flag, e.flag)
                  | check(tile, "unread inputs", !(a1.empty() && b1.empty() && a2.empty() && b2.empty() && scl.empty()), 0);
        printf("tile %d %s: valid=%u change=%u flag=%u\n", tile, tfail ? "FAIL" : "ok",
               (unsigned)vc, (unsigned)cc, (unsigned)flag);
        fail |= tfail;
    }
    printf("%s (spec v%d, 2 tiles)\n", fail ? "SPEC SMOKE FAILED" : "SPEC SMOKE PASSED", SPEC_VERSION);
    return fail;
}
