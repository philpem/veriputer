// Include inside each module body: these are module-local selector values.
// There is deliberately no global preprocessor guard, so every module gets
// its own constants even when multiple modules share one compilation unit.
/* verilator lint_off UNUSEDPARAM */
localparam integer SHIFTER_SERIAL = 0;
localparam integer SHIFTER_BARREL = 1;
localparam integer CRC_SERIAL = 0;
localparam integer CRC_PARALLEL = 1;
/* verilator lint_on UNUSEDPARAM */
