// c2_band.i32 (c1_band.i32 without HARM_EN) + c1_nodata.u8
// -> c4_nd.i32 (raw, ND x 2^F_ND), c4_valid.u8.
#include "unit_tb.h"

using namespace hca;

int main(int argc, char **argv) {
    tb::Run run(argc, argv, "C4");
    const char *band_file = Cfg::HARM_EN ? "c2_band.i32" : "c1_band.i32";
    for (const std::string &c : run.cases()) {
        std::vector<int32_t> band, nd;
        std::vector<uint8_t> nodata, valid;
        if (!run.load(c, band_file, band, 4 * TILE_PIX) || !run.load(c, "c1_nodata.u8", nodata, 2 * TILE_PIX) ||
            !run.load(c, "c4_nd.i32", nd, 2 * TILE_PIX) || !run.load(c, "c4_valid.u8", valid, 2 * TILE_PIX)) continue;
        run.begin(c);

        hls::stream<Cfg::band_px_t> in("in");
        hls::stream<Cfg::nd_px_t> out("out");
        for (int i = 0; i < TILE_PIX; i++) {
            Cfg::band_px_t p;
            for (int d = 0; d < 2; d++) {
                for (int s = 0; s < 2; s++) p.b[d][s] = band[4 * i + 2 * d + s];
                p.nodata[d] = nodata[2 * i + d];
            }
            in.write(p);
        }
        c4_top(in, out);

        for (int i = 0; i < TILE_PIX; i++) {
            Cfg::nd_px_t q = out.read();
            for (int d = 0; d < 2; d++) {
                run.eq(d ? "nd_t2" : "nd_t1", i, tb::raw_of(q.nd[d]), nd[2 * i + d]);
                run.eq(d ? "valid_t2" : "valid_t1", i, q.valid[d], valid[2 * i + d]);
            }
        }
        run.end(!in.empty() || !out.empty());
    }
    return run.finish();
}