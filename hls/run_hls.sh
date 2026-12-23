#!/usr/bin/env bash
# run_hls.sh: C-sim, C synthesis, co-sim and Vivado implementation of the whole pipeline or of
# one component, through the config-file flow (v++ and vitis-run).
#
# Use this on Vitis 2025.2. Its Tcl flow (run_top.tcl, run_unit.tcl) leaves the design files
# out of C-sim, which then fails to link with "undefined symbol: top_a".
#
# Settings (environment variables):
#   VARIANT  a (default): every register on AXI4-Lite
#            a2: as a, with the registers marked stable, so that HLS needs no copies of them
#            b: every register a compile-time constant. CfgLandslide16 only
#            c: as b, with C1-C6 fused into one loop
#            d1: as c, with the division replaced by cross-multiplication
#            d2: as d1, with the widths trimmed
#            r1, r3: as a, with C4 and C5 replaced by the division-free rule, T a constant
#            r2: as r1, with T writable
#            m1, m2: as a, with C4 and C5 replaced by the MLP, weights constants
#            m3: as m1, with the weights writable. The r and m variants are CfgBurn16 only
#   UNIT     u, c1, c2, c3, c4, c5 or c6: run that component instead of a whole pipeline
#   CFG      named configuration from hca_config.h, default CfgLandslide16 (CfgBurn16 for r1-m3)
#   ND_PIPE  C4's divider: 0, 1 or 2 (default; see c4_nd.h). d1 to m3 have no divider
#   MUL      m1-m3 only. lut: the MLP's multipliers in LUTs. Default: the tools choose. The build name
#            gets _lut
#   CLK      clock period in ns, default 6.67
#   CASES    optional, comma-separated case names; default every case of the config
#   SYN      0 to stop after C-sim (default 1)
#   COSIM    1 to add C/RTL co-simulation (default 0; slow, so use CASES to pick a few)
#   IMPL     1 to add Vivado synthesis, place and route (default 0)
#   STRAT    optional Vivado implementation strategy, e.g. Performance_Explore (default: Vivado's
#            default). It changes only the implementation run, not the RTL. The build name gets
#            _s<STRAT without underscores>, e.g. top_c_CfgLandslide16_p2_3p33ns_sPerformanceExplore
#
# Examples, from anywhere:
#   UNIT=c2 bash hls/run_hls.sh
#   SYN=0 bash hls/run_hls.sh                                         # C-sim only
#   COSIM=1 IMPL=1 CASES=block_change,all_cloud_t2,harmonise_random bash hls/run_hls.sh
#   for v in d1 d2; do VARIANT=$v COSIM=1 IMPL=1 bash hls/run_hls.sh; done
#   VARIANT=r1 SYN=0 bash hls/run_hls.sh                               # H3's rule, C-sim only
#   for v in m1 m2 m3; do VARIANT=$v MUL=lut COSIM=1 IMPL=1 bash hls/run_hls.sh; done
#   VARIANT=c CLK=3.33 STRAT=Performance_Explore IMPL=1 bash hls/run_hls.sh
#
# Before running:
#   source /tools/Xilinx/2025.2/Vitis/settings64.sh
#   (cd model && python make_vectors.py && python make_fixed_regs.py && python variant_d.py)
#   (cd model && python make_slot_vectors.py)                          # for r1-m3
#
# Keep harmonise_random in any co-sim of a or a2: it is the only case from make_vectors.py
# that can catch crossed registers. Co-sim of the others always runs fixed_regs, the one case
# that uses the constants built into the RTL; CASES applies to their C-sim only. Likewise, co-sim
# of r1-m3 always runs slot_edges and slot_registers.
#
# Output goes to hls/build/<name>/ and the log to hls/build/logs/<name>.log. Each run deletes
# the previous build of the same name, so give COSIM and IMPL together. With IMPL=1, the
# resources and timing also go into results/impl.csv, one row per build name.

set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
vec="$(cd "$here/.." && pwd)/vectors"

die() { echo "run_hls.sh: $*" >&2; exit 1; }

unit="${UNIT:-}"
var="${VARIANT:-a}"
case "$var" in [rm]?) cfg=CfgBurn16 ;; *) cfg=CfgLandslide16 ;; esac
cfg="${CFG:-$cfg}"
ndp="${ND_PIPE:-2}"
clk="${CLK:-6.67}"
cases="${CASES:-}"
strat="${STRAT:-}"
mul="${MUL:-}"

[ -n "$unit" ] && [ -n "${VARIANT:-}" ] && die "set UNIT or VARIANT, not both"
# These four go into the name of the build folder, which is deleted and remade below.
[[ "$cfg" =~ ^[A-Za-z0-9_]+$ ]] || die "CFG must be a configuration name, got '$cfg'"
[[ "$ndp" =~ ^[012]$ ]] || die "ND_PIPE must be 0, 1 or 2, got '$ndp'"
[[ "$clk" =~ ^[0-9]+(\.[0-9]+)?$ ]] || die "CLK must be a clock period in ns, got '$clk'"
[[ "$strat" =~ ^[A-Za-z0-9_]*$ ]] || die "STRAT must be a Vivado strategy name, got '$strat'"
[[ -z "$mul" || ( "$mul" == lut && "$var" == m? ) ]] || die "MUL can only be lut, and only for m1, m2 and m3"
[ -d "$vec/$cfg" ] || die "no vectors in $vec/$cfg. Run: (cd model && python make_vectors.py)"
for t in vitis-run v++; do
    command -v "$t" >/dev/null || die "$t is not on PATH. Source Vitis's settings64.sh first"
done

flags="-std=c++14 -I$here/include -I$here/components -I$here/units -I$here/top -DHCA_CFG=$cfg -DHCA_ND_PIPE=$ndp"
upsampler="$here/components/u_upsample_scl.cpp"
argv="$vec${cases:+ $cases}"
argv_cosim="$argv"

if [ -n "$unit" ]; then
    top="${unit}_top"
    design=("$here/units/$unit/${unit}_top.cpp")
    tb="$here/units/$unit/${unit}_tb.cpp"
    label="${unit^^}"
    name="${unit}_$cfg"
    case "$unit" in
        u|c3) design+=("$upsampler") ;;
        c1|c2|c4|c5|c6) ;;
        *) die "UNIT must be u or c1 to c6, got '$unit'" ;;
    esac
else
    top="top_$var"
    design=("$here/top/top_$var.cpp" "$upsampler")
    label="TOP_${var^^}"
    name="top_${var}_$cfg"
    case "$var" in
        a) tb="$here/top/top_tb.cpp" ;;
        a2) tb="$here/top/top_tb.cpp"   # variant a's source, built with one more flag
           top="top_a"
           design=("$here/top/top_a.cpp" "$upsampler")
           label="TOP_A"
           flags="$flags -DHCA_STABLE_REGS" ;;
        b|c|d1|d2) tb="$here/top/top_const_tb.cpp"
           [ -f "$vec/$cfg/fixed_regs.h" ] || die "$vec/$cfg/fixed_regs.h not found. Variant $var needs CFG=CfgLandslide16 and: (cd model && python make_fixed_regs.py)"
           [ "${var#d}" = "$var" ] || [ -f "$vec/$cfg/fixed_regs/${var}_result.u32" ] || die "no expected results for $var. Run: (cd model && python variant_d.py)"
           flags="$flags -I$vec/$cfg -DHCA_VARIANT=$var"
           argv_cosim="$vec fixed_regs" ;;
        r1|r2|r3|m1|m2|m3) tb="$here/top/top_slot_tb.cpp"
           design=("$here/top/top_slot.cpp" "$upsampler")
           [ -f "$vec/$cfg/slot_sets.h" ] || die "$vec/$cfg/slot_sets.h not found. Variant $var needs CFG=CfgBurn16 and: (cd model && python make_slot_vectors.py)"
           flags="$flags -I$vec/$cfg -DHCA_VARIANT=$var -DSLOT_$var${mul:+ -DMLP_MUL_LUT}"
           argv_cosim="$vec slot_edges,slot_registers" ;;
        *) die "VARIANT must be a, a2, b, c, d1, d2, r1-r3 or m1-m3, got '$var'" ;;
    esac
fi
[ -z "$unit" ] && [[ "$var" == [drm]? ]] || name="${name}_p$ndp"   # no divider in d1 to m3
name="${name}${mul:+_$mul}"
name="${name}_${clk/./p}ns"
[ -n "$strat" ] && name="${name}_s${strat//_/}"   # default-strategy names stay as before

mkdir -p "$here/build/logs"
cd "$here/build" || exit 1   # the tools also write files to the current folder
log="logs/$name.log"
rm -rf "./$name"
mkdir "$name"
: > "$log"

conf="$name/hls_config.cfg"
{
    echo "part=xck26-sfvc784-2LV-c"
    echo
    echo "[hls]"
    echo "flow_target=vivado"
    echo "clock=$clk"
    echo "syn.top=$top"
    for f in "${design[@]}"; do
        echo "syn.file=$f"
        echo "syn.file_cflags=$f,$flags"
    done
    echo "tb.file=$tb"
    echo "tb.file_cflags=$tb,$flags"
    echo "csim.argv=$argv"
    echo "cosim.argv=$argv_cosim"
    echo "# no auto-rewind (HLS 200-656 deadlock risk)"
    echo "syn.compile.enable_auto_rewind=false"
    echo "vivado.flow=impl"
    echo "vivado.rtl=verilog"
    [ -n "$strat" ] && echo "vivado.impl_strategy=$strat"
} > "$conf"

# The resources and timing that Vivado printed, as one row of results/impl.csv. BRAM counts
# 18 Kb halves; path_ns is the longest path after routing, at this target clock.
record() {
    local csv="$here/../results/impl.csv" row
    row="$(awk -v name="$name" -v clk="$clk" '
        /Post-Implementation Resource usage/ { on = 1 }
        on && /^(LUT|FF|DSP|BRAM|SRL|CLB):/  { sub(":", "", $1); v[$1] = $2 }
        on && /CP achieved post-implementation:/ { cp = $NF }
        on && /^Timing /                     { met = ($2 == "met") ? "yes" : "no" }
        END { if (on) print name "," clk "," v["LUT"] "," v["FF"] "," v["DSP"] "," v["BRAM"] "," v["SRL"] "," v["CLB"] "," cp "," met }
    ' "$log")"
    [ -n "$row" ] || { echo "Resources: not found in the log"; return; }
    mkdir -p "$here/../results"
    {
        echo "build,clock_ns,LUT,FF,DSP,BRAM18,SRL,CLB,path_ns,timing_met"
        { [ -f "$csv" ] && grep -vE "^(build|$name)," "$csv"; echo "$row"; } | sort
    } > "$csv.new"
    mv "$csv.new" "$csv"
    awk -F, '{ printf "  %-38s %8s %6s %6s %4s %7s %4s %5s %8s %s\n", $1, $2, $3, $4, $5, $6, $7, $8, $9, $10 }' "$csv"
}

step() {  # title, command...
    echo
    echo ">>> $name: $1"
    shift
    "$@" 2>&1 | tee -a "$log" || die "failed. Full log: hls/build/$log"
}

step "C-sim" vitis-run --mode hls --csim --config "$conf" --work_dir "$name"
grep -q "^ *$label PASSED" "$log" || die "C-sim didn't pass. Full log: hls/build/$log"

if [ "${SYN:-1}" != "0" ]; then
    step "C synthesis" v++ -c --mode hls --config "$conf" --work_dir "$name"
    if [ "${COSIM:-0}" = "1" ]; then
        step "co-sim" vitis-run --mode hls --cosim --config "$conf" --work_dir "$name"
        grep -q "co-simulation finished: PASS" "$log" || die "co-sim didn't pass. Full log: hls/build/$log"
    fi
    if [ "${IMPL:-0}" = "1" ]; then
        step "implementation" vitis-run --mode hls --impl --config "$conf" --work_dir "$name"
    fi
fi

echo
echo "==================== $name ===================="
grep -E "^ *$label PASSED" "$log" | sort -u
grep -oE "C/RTL co-simulation finished: [A-Z]+" "$log" | sort -u
if [ "${SYN:-1}" != "0" ]; then
    grep -oE "Final II = [0-9]+, Depth = [0-9]+, loop '[^']*'" "$log" | sort -u
    if [ -z "$unit" ] && [[ "$var" == r[13] ]]; then
        rtl="$(find "$name" -path '*/syn/verilog/*slot_rule*.v')"
        if [ -z "$rtl" ]; then echo "Constants: no slot module found to check"
        elif echo "$rtl" | xargs grep -qE "^ *input .*\bT;"; then echo "Constants: T is NOT folded into the slot"
        else echo "Constants: T is folded into the slot"; fi
    elif [ -z "$unit" ] && [[ "$var" == m[12] ]]; then
        if [ -z "$(find "$name" -path '*/syn/verilog/*slot_mlp_fixed*.v')" ]; then echo "Constants: no slot module found to check"
        elif [ -n "$(find "$name" -path '*/syn/verilog/*ROM*.v')" ]; then echo "Constants: weights are in a ROM, NOT folded into the slot"
        else echo "Constants: weights are folded into the slot"; fi
    elif [ -z "$unit" ] && [[ "$var" == [bcd]* ]]; then
        # Registers should have been folded into the logic. A module input named after one wasn't.
        rtl="$(find "$name" -path '*/syn/verilog/*.v')"
        if [ -z "$rtl" ]; then
            echo "Constants: no RTL found to check"
        elif left="$(echo "$rtl" | tr '\n' '\0' | xargs -0 grep -lE "^ *input .*(gain|offset|invalid_classes)")"; then
            echo "Constants: NOT folded in these modules:"
            echo "$left"
        else
            echo "Constants: no gain, offset or class-mask inputs left in the RTL"
        fi
    fi
    [ "${IMPL:-0}" = "1" ] && { echo "Resources (results/impl.csv):"; record; }
    echo "Reports, under hls/build/:"
    find "$name" -path '*/report/*' -name '*.rpt' | sort
fi
echo "Log: hls/build/$log"
