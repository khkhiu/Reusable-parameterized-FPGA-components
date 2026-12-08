// c1_band.i32 + c1_nodata.u8 + gain, offset -> c2_band.i32;
// nodata must pass through unchanged. Only for configurations with HARM_EN.
#include "unit_tb.h"

using namespace hca;

int main(int argc, char **argv) {
    tb::Run run(argc, argv, "C2");
    for (const std::string &c : run.cases()) {
        std::vector<int32_t> band_in, band_out;
        std::vector<uint8_t> nodata;
        tb::Regs r;
        if (!run.load(c, "c1_band.i32", band_in, 4 * TILE_PIX) || !run.load(c, "c1_nodata.u8", nodata, 2 * TILE_PIX) ||
            !run.load(c, "c2_band.i32", band_out, 4 * TILE_PIX) || !run.regs(c, r)) continue;
        run.begin(c);

        gain_t gain[2][2];
        boff_t offset[2][2];
        for (int d = 0; d < 2; d++)
            for (int s = 0; s < 2; s++) {
                tb::set_raw(gain[d][s], r.gain[d][s]);
                offset[d][s] = r.offset[d][s];
            }

        hls::stream<Cfg::band_px_t> in("in"), out("out");
        for (int i = 0; i < TILE_PIX; i++) {
            Cfg::band_px_t p;
            for (int d = 0; d < 2; d++) {
                for (int s = 0; s < 2; s++) p.b[d][s] = band_in[4 * i + 2 * d + s];
                p.nodata[d] = nodata[2 * i + d];
            }
            in.write(p);
        }
        c2_top(in, gain, offset, out);

        for (int i = 0; i < TILE_PIX; i++) {
            Cfg::band_px_t p = out.read();
            for (int d = 0; d < 2; d++) {
                for (int s = 0; s < 2; s++)
                    run.eq("band", i, p.b[d][s].to_int(), band_out[4 * i + 2 * d + s]);
                run.eq("nodata", i, p.nodata[d], nodata[2 * i + d]);
            }
        }
        run.end(!in.empty() || !out.empty());
    }
    return run.finish();
}
