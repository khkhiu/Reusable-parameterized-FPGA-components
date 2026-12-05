# run_spec_smoke.tcl: C-sim + C synthesis of spec_smoke_top.
# Run from any folder (paths are absolute, relative to this script):
# Vitis HLS 2023.x / 2024.1:  vitis_hls -f run_spec_smoke.tcl
# Vitis 2024.2 and later:     vitis-run --mode hls --tcl run_spec_smoke.tcl
# Output goes to build/ (ignored by .gitignore).

# Absolute paths: Vitis 2025.2 rewrites relative design-file paths wrongly (hls.app
# recorded ../spec_smoke_top.cpp and -I../include unchanged from inside build/spec_smoke/,
# so C-sim silently skipped the design file and the link failed).
set here  [file dirname [file normalize [info script]]]
set inc   "-I[file normalize $here/../include] -std=c++14"

open_project -reset $here/build/spec_smoke
open_solution -reset sol -flow_target vivado
set_top spec_smoke_top
add_files     $here/spec_smoke_top.cpp -cflags $inc
add_files -tb $here/spec_smoke_tb.cpp  -cflags $inc

set_part xck26-sfvc784-2LV-c
create_clock -period 6.67 -name default

# no auto-rewind (HLS 200-656 deadlock risk).
config_compile -enable_auto_rewind=false

csim_design
csynth_design
if {[info exists ::env(SMOKE_COSIM)] && $::env(SMOKE_COSIM) eq "1"} {
    cosim_design
}
exit