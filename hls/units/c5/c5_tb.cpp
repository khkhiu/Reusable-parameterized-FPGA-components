// c4_nd.i32 + c4_valid.u8 + T -> c5_change.u8, c5_valid.u8.
#include "unit_tb.h"

using namespace hca;

int main(int argc, char **argv) {
    tb::Run run(argc, argv, "C5");
    for (const std::string &c : run.cases()) {
        std::vector<int32_t> nd;
        std::vector<uint8_t> nd_valid, change, valid;
        tb::Regs r;
        if (!run.load(c, "c4_nd.i32", nd, 2 * TILE_PIX) || !run.load(c, "c4_valid.u8", nd_valid, 2 * TILE_PIX) ||
            !run.load(c, "c5_change.u8", change, TILE_PIX) || !run.load(c, "c5_valid.u8", valid, TILE_PIX) ||
            !run.regs(c, r)) continue;
        run.begin(c);

        Cfg::thr_t T;
        tb::set_raw(T, r.T);
        hls::stream<Cfg::nd_px_t> in("in");
        hls::stream<Cfg::chg_px_t> out("out");
        for (int i = 0; i < TILE_PIX; i++) {
            Cfg::nd_px_t q;
            for (int d = 0; d < 2; d++) {
                tb::set_raw(q.nd[d], nd[2 * i + d]);
                q.valid[d] = nd_valid[2 * i + d];
            }
            in.write(q);
        }
        c5_top(in, T, out);

        for (int i = 0; i < TILE_PIX; i++) {
            Cfg::chg_px_t p = out.read();
            run.eq("change", i, p.change, change[i]);
            run.eq("valid", i, p.valid, valid[i]);
        }
        run.end(!in.empty() || !out.empty());
    }
    return run.finish();
}