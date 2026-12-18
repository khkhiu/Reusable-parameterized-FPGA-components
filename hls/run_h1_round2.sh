#!/usr/bin/env bash
# run_h1_round2.sh: the second round of H1 builds, unattended.
#   1. A, B, C, D1 and D2 at 2.5 ns, default strategy, with co-simulation (new RTL).
#   2. The same five variants at 6.67, 5, 4, 3.33 and 2.5 ns with Performance_Explore. The RTL is
#      the same as the default build at that clock, so there is no co-simulation; the script
#      checks that the RTL really is the same.
# Commit the predictions in results/predictions.md before starting.
#
# Run from anywhere:
#   source /tools/Xilinx/2025.2/Vitis/settings64.sh
#   bash hls/run_h1_round2.sh            # or: nohup bash hls/run_h1_round2.sh > round2.out 2>&1 &
#
# A build that fails C-sim, co-sim or a tool step is listed at the end, and the round goes on.
# Each build's own output is in hls/build/logs/round2/<name>.out, its tool log in
# hls/build/logs/<name>.log. At the end it runs collect_results.py and prints a summary.

set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
variants="a b c d1 d2"
strat="Performance_Explore"
cases="block_change,all_cloud_t2,harmonise_random"   # C-sim of all; co-sim of a (b to d2 use fixed_regs)
out="$here/build/logs/round2"
mkdir -p "$out"

ok=(); failed=(); rtl_same=(); rtl_diff=()

name_of() {  # variant clock [strategy]: the build name run_hls.sh will use
    local v="$1" c="$2" s="${3:-}" n="top_${1}_CfgLandslide16"
    [ "${v#d}" = "$v" ] && n="${n}_p2"
    n="${n}_${c/./p}ns"
    [ -n "$s" ] && n="${n}_s${s//_/}"
    echo "$n"
}

run() {  # name, then the settings for run_hls.sh
    local n="$1" t0=$SECONDS; shift
    echo "$(date '+%F %T')  start  $n"
    # Defaults first, so a COSIM or STRAT left in your shell cannot leak in; "$@" overrides them.
    if env UNIT= COSIM=0 STRAT= SYN=1 "$@" CFG=CfgLandslide16 ND_PIPE=2 CASES="$cases" IMPL=1 bash "$here/run_hls.sh" > "$out/$n.out" 2>&1; then
        ok+=("$n"); echo "$(date '+%F %T')  done   $n ($(( (SECONDS - t0) / 60 )) min)"
    else
        failed+=("$n"); echo "$(date '+%F %T')  FAILED $n: see $out/$n.out"
    fi
}

same_rtl() {  # strategy build, default build: compare the generated Verilog, ignoring comments
    local s="$here/build/$1/hls/syn/verilog" d="$here/build/$2/hls/syn/verilog"
    if [ ! -d "$s" ] || [ ! -d "$d" ]; then
        rtl_diff+=("$1 (no RTL to compare with $2)")
    elif diff -r -q -I '^ *//' "$d" "$s" > /dev/null; then
        rtl_same+=("$1")
    else
        rtl_diff+=("$1 (differs from $2)")
    fi
}

echo "== 1. 2.5 ns, default strategy, with co-sim =="
for v in $variants; do
    run "$(name_of "$v" 2.5)" VARIANT="$v" CLK=2.5 COSIM=1
done

echo "== 2. $strat at every clock =="
for c in 6.67 5 4 3.33 2.5; do
    for v in $variants; do
        n="$(name_of "$v" "$c" "$strat")"
        run "$n" VARIANT="$v" CLK="$c" STRAT="$strat"
        same_rtl "$n" "$(name_of "$v" "$c")"
    done
done

echo "== Collecting =="
python3 "$here/collect_results.py"

echo
echo "==================== Round 2 summary ===================="
echo "Built: ${#ok[@]}   Failed: ${#failed[@]}"
for n in "${failed[@]}"; do echo "  FAILED: $n"; done
echo "RTL same as the default build: ${#rtl_same[@]} of $(( ${#rtl_same[@]} + ${#rtl_diff[@]} ))"
for n in "${rtl_diff[@]}"; do echo "  CHECK: $n"; done
echo "II and co-sim, from the logs:"
for n in "${ok[@]}"; do
    log="$here/build/logs/$n.log"
    ii="$(grep -oE "Final II = [0-9]+" "$log" | sort -u | tr '\n' ' ')"
    cs="$(grep -oE "co-simulation finished: [A-Z]+" "$log" | sort -u)"
    printf "  %-52s %s %s\n" "$n" "${ii:-no II found}" "$cs"
done
