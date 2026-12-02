# run_spec_smoke.tcl: C-sim + C synthesis of spec_smoke_top.
# Run from hls/spec_smoke/:
# Vitis HLS 2023.x / 2024.1:  vitis_hls -f run_spec_smoke.tcl
# Vitis 2024.2 and later:     vitis-run --mode hls --tcl run_spec_smoke.tcl
# Output goes to build/ (ignored by .gitignore).

set inc   "-I../include -std=c++14"

open_project -reset build/spec_smoke
set_top spec_smoke_top
add_files     spec_smoke_top.cpp -cflags $inc
add_files -tb spec_smoke_tb.cpp  -cflags $inc

open_solution -reset sol -flow_target vivado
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