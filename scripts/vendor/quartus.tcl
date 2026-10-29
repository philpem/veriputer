package require ::quartus::project
package require ::quartus::flow
set source_dir [file dirname [file normalize [info script]]]
set device 5CGXFC7C7F23C8
foreach argument $quartus(args) {
    if {[string match EP2C* $argument] || [string match 5C* $argument]} {
        set device $argument
    }
}
file mkdir [file join $source_dir quartus-$device]
cd [file join $source_dir quartus-$device]
project_new t425_hw -overwrite
if {[string match EP2C* $device]} {
    set_global_assignment -name FAMILY "Cyclone II"
} else {
    set_global_assignment -name FAMILY "Cyclone V"
}
set_global_assignment -name DEVICE $device
set_global_assignment -name TOP_LEVEL_ENTITY t425_hw
set_global_assignment -name VERILOG_INPUT_VERSION VERILOG_2001
set_global_assignment -name SEARCH_PATH [file join $source_dir snapshot rtl t425]
set input [open [file join $source_dir source-list.txt] r]
foreach name [split [read $input] "\n"] {
    if {$name ne ""} {
        set_global_assignment -name VERILOG_FILE [file join $source_dir $name]
    }
}
close $input
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
set_global_assignment -name NUM_PARALLEL_PROCESSORS 1
set_global_assignment -name SDC_FILE [file join $source_dir core.sdc]
source [file join $source_dir virtual-pins.tcl]
execute_module -tool map
if {[lsearch -exact $quartus(args) --fit] >= 0} {
    execute_module -tool fit
}
project_close
