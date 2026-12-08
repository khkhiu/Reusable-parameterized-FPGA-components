// scl_t{1,2}.u8 (20 m) + invalid_classes -> c3_valid.u8.
#include "unit_tb.h"

using namespace hca;

int main(int argc, char **argv) {
    tb::Run run(argc, argv, "C3");
    for (const std::string &c : run.cases()) {
        if (!run.has(c, "c3_valid.u8")) { run.skip(); continue; }  // configs with the all-valid stub
        std::vector<uint8_t> scl[2], want;
        tb::Regs r;
        if (!run.load(c, "scl_t1.u8", scl[0], LR_PIX) || !run.load(c, "scl_t2.u8", scl[1], LR_PIX) ||
            !run.load(c, "c3_valid.u8", want, TILE_PIX) || !run.regs(c, r)) continue;
        run.begin(c);

        hls::stream<scl_t> s1("scl_t1"), s2("scl_t2");
        hls::stream<Cfg::mask_px_t> out("out");
        for (int i = 0; i < LR_PIX; i++) { s1.write(scl[0][i]); s2.write(scl[1][i]); }
        c3_top(s1, s2, r.invalid_classes, out);

        for (int i = 0; i < TILE_PIX; i++) run.eq("valid", i, out.read().valid, want[i]);
        run.end(!s1.empty() || !s2.empty() || !out.empty());
    }
    return run.finish();
}