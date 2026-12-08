#!/usr/bin/env bash
# run_all_units.sh: runs run_unit.tcl for every unit and configuration, then prints a summary.
#
# Before running, from the repo root:
#   source ~/Documents/programs/Vitis_HLS/2023.2/settings64.sh
#   (cd model && python make_vectors.py)
#
# Usage, from the repo root:
#   SYN=0 bash hls/run_all_units.sh                  # C-sim only (quick first pass)
#   bash hls/run_all_units.sh                        # C-sim + csynth
#   COSIM=1 CASES=nd_edges bash hls/run_all_units.sh # adds co-sim on the listed cases
#
# Optional settings (environment variables):
#   UNITS   units to run, default "u c1 c2 c3 c4 c5 c6"
#   CFGS    configurations to run, default: every folder in vectors/
#   NO_C2   configurations without C2 (HARM_EN off), default CfgLandslide16Min
#   NO_C3   configurations without C3/mask vectors (minimal pipeline), default CfgLandslide16Min
#   SYN, COSIM, CASES are passed straight through to run_unit.tcl.
#
# Full logs: hls/build/logs/<unit>_<cfg>[_p<ND_PIPE>].log

set -u
here="$(cd "$(dirname "$0")" && pwd)"
vec="$(cd "$here/.." && pwd)/vectors"
logs="$here/build/logs"
mkdir -p "$logs"

if [ ! -d "$vec" ] || [ -z "$(ls -A "$vec" 2>/dev/null)" ]; then
    echo "No vectors in $vec. Run: (cd model && python make_vectors.py)"
    exit 1
fi

UNITS="${UNITS:-u c1 c2 c3 c4 c5 c6}"
# Only folders are configurations (vectors/ also holds MANIFEST.json).
CFGS="${CFGS:-$(find "$vec" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort)}"
NO_C2="${NO_C2:-CfgLandslide16Min}"
NO_C3="${NO_C3:-CfgLandslide16Min}"

if [ ! -f "$here/run_unit.tcl" ]; then
    echo "run_unit.tcl not found in $here/. It must sit in hls/, next to this script."
    exit 1
fi

if ! command -v vitis_hls >/dev/null 2>&1 && ! command -v vitis-run >/dev/null 2>&1; then
    echo "Neither vitis_hls nor vitis-run is on PATH. Run first:"
    echo "  source ~/Documents/programs/Vitis_HLS/2023.2/settings64.sh"
    exit 1
fi

run_hls() {
    if command -v vitis_hls >/dev/null 2>&1; then
        vitis_hls -f "$here/run_unit.tcl"
    elif command -v vitis-run >/dev/null 2>&1; then
        vitis-run --mode hls --tcl "$here/run_unit.tcl"
    else
        echo "Neither vitis_hls nor vitis-run found. Source settings64.sh first." >&2
        return 127
    fi
}

summary=""
bad=0
first_cfg="$(echo $CFGS | awk '{print $1}')"

run_one() {  # unit cfg [nd_pipe]
    local u=$1 c=$2 p=${3:-}
    local name="${u}_${c}${p:+_p$p}"
    local log="$logs/$name.log"
    local rpt="$here/build/$name/sol"

    echo ">>> $name"
    UNIT=$u CFG=$c ND_PIPE=$p run_hls > "$log" 2>&1

    # Expected number of cases: the CASES list if given, otherwise every case folder.
    local expect
    if [ -n "${CASES:-}" ]; then
        expect=$(echo "$CASES" | tr ',' '\n' | grep -c .)
    else
        expect=$(find "$vec/$c" -mindepth 1 -maxdepth 1 -type d | wc -l)
    fi

    local csim
    csim=$(grep -E "(PASSED|FAILED), $c" "$log" | tail -1)
    if [ -z "$csim" ]; then
        local err
        err=$(grep -m1 -iE "error|not found|abort|segmentation" "$log" | cut -c1-160)
        csim="NO RESULT, first error line: ${err:-none found, see log}"
    fi

    local line="$name
    C-sim:  $csim   [expected $expect cases]"
    if ! echo "$csim" | grep -q "PASSED"; then bad=$((bad + 1)); fi

    if [ "${SYN:-1}" != "0" ]; then
        local clk="?"
        if [ -f "$rpt/syn/report/csynth.xml" ]; then
            clk=$(grep -o '<EstimatedClockPeriod>[^<]*' "$rpt/syn/report/csynth.xml" | head -1 | sed 's/.*>//')
        fi
        local iis
        iis=$(grep -o "Final II = [0-9]*, Depth = [0-9]*, loop '[^']*'" "$log" | sort -u | sed 's/^/            /')
        [ -z "$iis" ] && iis="            (no pipelining lines found, check the log)"
        line="$line
    csynth: estimated clock $clk ns (target 6.67)
$iis"
    fi

    if [ "${COSIM:-0}" = "1" ]; then
        local co
        co=$(grep -o "C/RTL co-simulation finished: [A-Z]*" "$log" | tail -1)
        [ -z "$co" ] && co="NO RESULT (see log)"
        echo "$co" | grep -q "PASS" || bad=$((bad + 1))
        line="$line
    co-sim: $co"
    fi

    summary="$summary
$line"
}

for u in $UNITS; do
    for c in $CFGS; do
        # U isn't templated, so one configuration is enough.
        if [ "$u" = "u" ] && [ "$c" != "$first_cfg" ]; then continue; fi
        if [ "$u" = "c2" ] && echo " $NO_C2 " | grep -q " $c "; then continue; fi
        if [ "$u" = "c3" ] && echo " $NO_C3 " | grep -q " $c "; then continue; fi
        run_one "$u" "$c"
        # C4 also has the restoring-divider variant.
        if [ "$u" = "c4" ]; then run_one "$u" "$c" 1; fi
    done
done

echo
echo "==================== SUMMARY ===================="
echo "$summary"
echo
if [ "$bad" -eq 0 ]; then
    echo "All runs passed. Check above that every 'Final II' is 1 and every clock is under 6.67 ns."
else
    echo "$bad run(s) failed or gave no result. Logs are in $logs/"
fi
exit $bad