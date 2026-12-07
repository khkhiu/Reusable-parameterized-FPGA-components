// unit_tb.h: shared testbench helpers. Each unit testbench reads the previous stage's
// expected output from vectors/<config>/<case>/, runs one component, and compares its
// output with the next file bit for bit (layout: model/README.md).
//
// Testbench arguments (run_unit.tcl passes them):
// argv[1]  vector root, default ../../vectors
// argv[2]  optional comma-separated case names; default every case of the config
// Exit status is non-zero if any case fails or no case was checked.
#ifndef UNIT_TB_H
#define UNIT_TB_H

#include <dirent.h>
#include <algorithm>
#include <cctype>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>
#include "units.h"

namespace tb {

// Raw bits of a fixed-point value as a signed or unsigned integer, and the reverse.
template <int W, int I>
long raw_of(const ap_fixed<W, I> &x) { ap_int<W> r = x.range(W - 1, 0); return r.to_int64(); }
template <int W, int I>
long raw_of(const ap_ufixed<W, I> &x) { ap_uint<W> r = x.range(W - 1, 0); return (long)r.to_uint64(); }
template <int W, int I>
void set_raw(ap_fixed<W, I> &x, long raw) { x.range(W - 1, 0) = ap_int<W>(raw); }
template <int W, int I>
void set_raw(ap_ufixed<W, I> &x, long raw) { x.range(W - 1, 0) = ap_uint<W>(raw); }

// Runtime registers of a case, raw integers from meta.json "regs_raw".
struct Regs {
    long l2a_offset[2], gain[2][2], offset[2][2], invalid_classes, T, P, V_min;
};

// Integers of one key's value (a number or nested arrays of numbers) in a JSON text.
inline bool json_ints(const std::string &s, const std::string &key, size_t from, std::vector<long> &out) {
    size_t p = s.find("\"" + key + "\":", from);
    if (p == std::string::npos) return false;
    out.clear();
    int depth = 0;
    for (p = s.find(':', p) + 1; p < s.size(); p++) {
        char c = s[p];
        if (c == '[') depth++;
        else if (c == ']') depth--;
        else if ((c == ',' || c == '}') && depth == 0) break;
        else if (c == '-' || std::isdigit((unsigned char)c)) {
            char *end;
            out.push_back(std::strtol(&s[p], &end, 10));
            p = end - s.data() - 1;
        }
    }
    return true;
}

class Run {
public:
    Run(int argc, char **argv, const char *unit) : unit_(unit), checked_(0), failed_(0) {
        root_ = argc > 1 ? argv[1] : "../../vectors";
        std::vector<std::string> only;
        if (argc > 2 && argv[2][0]) {
            std::stringstream ss(argv[2]);
            for (std::string c; std::getline(ss, c, ',');) if (!c.empty()) only.push_back(c);
        }
        std::string dir = root_ + "/" + CFG_NAME;
        if (DIR *dp = opendir(dir.c_str())) {
            while (dirent *e = readdir(dp)) {
                std::string n = e->d_name;
                if (n[0] == '.' || !exists(dir + "/" + n + "/meta.json")) continue;
                if (only.empty() || std::find(only.begin(), only.end(), n) != only.end())
                    cases_.push_back(n);
            }
            closedir(dp);
        }
        std::sort(cases_.begin(), cases_.end());
        printf("%s, %s (W_ND=%d DIR=%d HARM_EN=%d ND_PIPE=%d): %zu cases in %s\n", unit_, CFG_NAME,
               Cfg::W_ND, (int)Cfg::DIR, (int)Cfg::HARM_EN, Cfg::ND_PIPE, cases_.size(), dir.c_str());
    }

    const std::vector<std::string> &cases() const { return cases_; }
    std::string path(const std::string &c, const std::string &f) const {
        return root_ + "/" + CFG_NAME + "/" + c + "/" + f;
    }
    static bool exists(const std::string &p) { std::ifstream f(p.c_str()); return f.good(); }
    bool has(const std::string &c, const std::string &f) const { return exists(path(c, f)); }

    // Reads exactly n little-endian records of T. Missing or wrong-sized file: FAIL.
    template <class T>
    bool load(const std::string &c, const std::string &f, std::vector<T> &v, size_t n) {
        std::ifstream in(path(c, f).c_str(), std::ios::binary);
        v.assign(n, T());
        if (in) in.read(reinterpret_cast<char *>(v.data()), n * sizeof(T));
        if (in && in.gcount() == (std::streamsize)(n * sizeof(T)) && in.peek() == EOF) return true;
        printf("  %-24s FAIL cannot read %zu x %zu bytes from %s\n", c.c_str(), n, sizeof(T), f.c_str());
        failed_++;
        return false;
    }

    bool regs(const std::string &c, Regs &r) {
        std::ifstream in(path(c, "meta.json").c_str());
        std::stringstream ss;
        ss << in.rdbuf();
        std::string s = ss.str();
        size_t at = s.find("\"regs_raw\"");
        std::vector<long> v;
        bool ok = at != std::string::npos;
        ok = ok && json_ints(s, "l2a_offset", at, v) && v.size() == 2;
        if (ok) for (int d = 0; d < 2; d++) r.l2a_offset[d] = v[d];
        ok = ok && json_ints(s, "gain", at, v) && v.size() == 4;
        if (ok) for (int i = 0; i < 4; i++) r.gain[i / 2][i % 2] = v[i];
        ok = ok && json_ints(s, "offset", at, v) && v.size() == 4;
        if (ok) for (int i = 0; i < 4; i++) r.offset[i / 2][i % 2] = v[i];
        ok = ok && json_ints(s, "invalid_classes", at, v) && v.size() == 1 && (r.invalid_classes = v[0], true);
        ok = ok && json_ints(s, "T", at, v) && v.size() == 1 && (r.T = v[0], true);
        ok = ok && json_ints(s, "P", at, v) && v.size() == 1 && (r.P = v[0], true);
        ok = ok && json_ints(s, "V_min", at, v) && v.size() == 1 && (r.V_min = v[0], true);
        if (!ok) {
            printf("  %-24s FAIL cannot read regs_raw from meta.json\n", c.c_str());
            failed_++;
        }
        return ok;
    }

    // Compares one field; prints the first few mismatches of the case.
    void eq(const char *what, long i, long got, long want) {
        if (got == want) return;
        if (++errors_ <= 5)
            printf("    %s mismatch at record %ld (row %ld, col %ld): got %ld, expected %ld\n",
                   what, i, i / hca::TILE_W, i % hca::TILE_W, got, want);
    }

    // A case whose vectors have no output for this unit (the stage isn't in the config).
    void skip() { skipped_++; }

    void begin(const std::string &c) { case_ = c; errors_ = 0; }

    // Ends a case. leftovers: values left unread or unwritten in any stream.
    void end(bool leftovers) {
        if (leftovers) { printf("    streams not drained\n"); errors_++; }
        checked_++;
        if (errors_) failed_++;
        printf("  %-24s %s", case_.c_str(), errors_ ? "FAIL" : "ok");
        if (errors_) printf(" (%ld mismatches)", errors_);
        printf("\n");
    }

    int finish() const {
        bool pass = failed_ == 0 && checked_ > 0;
        printf("%s %s, %s: %d cases checked, %d failed\n", unit_, pass ? "PASSED" : "FAILED",
               CFG_NAME, checked_, failed_);
        if (checked_ == 0 && skipped_ > 0)
            printf("%s has no %s stage, so its vectors have nothing to check.\n", CFG_NAME, unit_);
        else if (checked_ == 0)
            printf("No cases found. Run model/make_vectors.py first.\n");
        return pass ? 0 : 1;
    }

private:
    const char *unit_;
    std::string root_, case_;
    std::vector<std::string> cases_;
    int checked_, failed_, skipped_ = 0;
    long errors_ = 0;
};

} // namespace tb
#endif