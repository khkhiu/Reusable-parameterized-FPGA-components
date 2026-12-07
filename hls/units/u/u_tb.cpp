// u_tb.cpp: U testbench. scl_t{1,2}.u8 -> u_scl_t{1,2}.u8, both dates.
#include "unit_tb.h"

using namespace hca;

int main(int argc, char **argv) {
    tb::Run run(argc, argv, "U");
    for (const std::string &c : run.cases()) {
        if (!run.has(c, "u_scl_t1.u8")) { run.skip(); continue; }  // configs without C3 have no U output
        std::vector<uint8_t> lr[2], want[2];
        if (!run.load(c, "scl_t1.u8", lr[0], LR_PIX) || !run.load(c, "scl_t2.u8", lr[1], LR_PIX) ||
            !run.load(c, "u_scl_t1.u8", want[0], TILE_PIX) || !run.load(c, "u_scl_t2.u8", want[1], TILE_PIX)) continue;
        run.begin(c);

        bool leftovers = false;
        for (int d = 0; d < 2; d++) {  // one call per date, as C3 instantiates one U per date
            hls::stream<scl_t> in("in"), out("out");
            for (int i = 0; i < LR_PIX; i++) in.write(lr[d][i]);
            u_top(in, out);
            for (int i = 0; i < TILE_PIX; i++)
                run.eq(d ? "scl_t2" : "scl_t1", i, out.read().to_int(), want[d][i]);
            leftovers |= !in.empty() || !out.empty();
        }
        run.end(leftovers);
    }
    return run.finish();
}