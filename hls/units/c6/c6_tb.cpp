// c5_change.u8 + c5_valid.u8 + c3_valid.u8 (all valid when the
// config has no C3) + P, V_min -> c6_result.u32 (flag, change_count, valid_count).
#include "unit_tb.h"

using namespace hca;

int main(int argc, char **argv) {
    tb::Run run(argc, argv, "C6");
    for (const std::string &c : run.cases()) {
        std::vector<uint8_t> change, valid, mask(TILE_PIX, 1);
        std::vector<uint32_t> want;
        tb::Regs r;
        if (!run.load(c, "c5_change.u8", change, TILE_PIX) || !run.load(c, "c5_valid.u8", valid, TILE_PIX) ||
            (run.has(c, "c3_valid.u8") && !run.load(c, "c3_valid.u8", mask, TILE_PIX)) ||
            !run.load(c, "c6_result.u32", want, 3) || !run.regs(c, r)) continue;
        run.begin(c);

        frac_t P;
        tb::set_raw(P, r.P);
        hls::stream<Cfg::chg_px_t> chg("chg");
        hls::stream<Cfg::mask_px_t> msk("mask");
        hls::stream<Cfg::tile_result_t> res("result");
        for (int i = 0; i < TILE_PIX; i++) {
            Cfg::chg_px_t p;
            p.change = change[i];
            p.valid = valid[i];
            chg.write(p);
            Cfg::mask_px_t m;
            m.valid = mask[i];
            msk.write(m);
        }
        c6_top(chg, msk, P, (cnt_t)r.V_min, res);

        Cfg::tile_result_t t = res.read();
        run.eq("flag", 0, t.flag.to_int(), want[0]);
        run.eq("change_count", 0, t.change_count.to_int(), want[1]);
        run.eq("valid_count", 0, t.valid_count.to_int(), want[2]);
        printf("    flag=%d change=%d valid=%d\n", t.flag.to_int(), t.change_count.to_int(), t.valid_count.to_int());
        run.end(!chg.empty() || !msk.empty() || !res.empty());
    }
    return run.finish();
}