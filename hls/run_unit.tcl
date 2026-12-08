# run_unit.tcl: C-sim, C synthesis and optional co-sim of one component on its own.
# Settings come from environment variables:
#   UNIT     u, c1, c2, c3, c4, c5 or c6 (required)
#   CFG      named configuration from hca_config.h, default CfgLandslide16. Also picks
#            the vector folder, vectors/<CFG>/
#   ND_PIPE  optional, overrides the config's ND_PIPE (C4 divider variant)
#   CASES    optional, comma-separated case names; default every case of the config
#   SYN      0 to skip C synthesis (default 1)
#   COSIM    1 to add C/RTL co-simulation (default 0; slow, so use CASES to pick a few)
#
# Examples, from anywhere (paths are resolved from this script):
#   UNIT=c4 vitis_hls -f hls/run_unit.tcl                          # 2023.x / 2024.1
#   UNIT=c4 CFG=CfgLandslide8 vitis-run --mode hls --tcl hls/run_unit.tcl   # 2024.2+
#   UNIT=c4 ND_PIPE=1 COSIM=1 CASES=nd_edges vitis_hls -f hls/run_unit.tcl
#
# Vectors must exist first: cd model && python make_vectors.py
# Output goes to hls/build/<unit>_<cfg>[_p<ND_PIPE>]/ (ignored by .gitignore).
# Paths are absolute because Vitis 2025.2 mishandles relative design-file paths.

proc env_or {name default} {
    if {[info exists ::env($name)] && $::env($name) ne ""} { return $::env($name) }
    return $default
}

set here  [file dirname [file normalize [info script]]]
set unit  [env_or UNIT ""]
set cfg   [env_or CFG CfgLandslide16]
set ndp   [env_or ND_PIPE ""]
set cases [env_or CASES ""]
set vec   [file normalize $here/../vectors]

set units {u c1 c2 c3 c4 c5 c6}
if {[lsearch -exact $units $unit] < 0} {
    puts "run_unit.tcl: set UNIT to one of: $units"
    exit 1
}

set flags "-std=c++14 -I$here/include -I$here/components -I$here/units -DHCA_CFG=$cfg"
set name  ${unit}_${cfg}
if {$ndp ne ""} {
    append flags " -DHCA_ND_PIPE=$ndp"
    append name "_p$ndp"
}

open_project -reset $here/build/$name
open_solution -reset sol -flow_target vivado
set_top ${unit}_top
add_files $here/units/$unit/${unit}_top.cpp -cflags $flags
if {$unit eq "u" || $unit eq "c3"} {
    add_files $here/components/u_upsample_scl.cpp -cflags $flags
}
add_files -tb $here/units/$unit/${unit}_tb.cpp -cflags $flags

set_part xck26-sfvc784-2LV-c
create_clock -period 6.67 -name default
# no auto-rewind (HLS 200-656 deadlock risk)
config_compile -enable_auto_rewind=false

# The testbench takes the vector root and an optional case list.
set argv_tb "$vec $cases"
csim_design -argv $argv_tb
if {[env_or SYN 1] ne "0"} {
    csynth_design
}
if {[env_or COSIM 0] eq "1"} {
    cosim_design -argv $argv_tb
}
exit