// dn_{a,b}_t{1,2}.u16 + l2a_offset -> c1_band.i32, c1_nodata.u8.
#include "unit_tb.h"

using namespace hca;

int main(int argc, char **argv) {
    tb::Run run(argc, argv, "C1");
    for (const std::string &c : run.cases()) {
        std::vector<uint16_t> dn[2][2];
        std::vector<int32_t> band;
        std::vector<uint8_t> nodata;
        tb::Regs r;
        if (!run.load(c, "dn_a_t1.u16", dn[0][0], TILE_PIX) || !run.load(c, "dn_b_t1.u16", dn[0][1], TILE_PIX) ||
            !run.load(c, "dn_a_t2.u16", dn[1][0], TILE_PIX) || !run.load(c, "dn_b_t2.u16", dn[1][1], TILE_PIX) ||
            !run.load(c, "c1_band.i32", band, 4 * TILE_PIX) || !run.load(c, "c1_nodata.u8", nodata, 2 * TILE_PIX) ||
            !run.regs(c, r)) continue;
        run.begin(c);

        hls::stream<dn_t> a1("a_t1"), b1("b_t1"), a2("a_t2"), b2("b_t2");
        hls::stream<Cfg::band_px_t> out("out");
        for (int i = 0; i < TILE_PIX; i++) {
            a1.write(dn[0][0][i]); b1.write(dn[0][1][i]);
            a2.write(dn[1][0][i]); b2.write(dn[1][1][i]);
        }
        c1_top(a1, b1, a2, b2, r.l2a_offset[T1], r.l2a_offset[T2], out);

        for (int i = 0; i < TILE_PIX; i++) {
            Cfg::band_px_t p = out.read();
            for (int d = 0; d < 2; d++) {
                for (int s = 0; s < 2; s++)
                    run.eq("band", i, p.b[d][s].to_int(), band[4 * i + 2 * d + s]);
                run.eq("nodata", i, p.nodata[d], nodata[2 * i + d]);
            }
        }
        run.end(!a1.empty() || !b1.empty() || !a2.empty() || !b2.empty() || !out.empty());
    }
    return run.finish();
}
