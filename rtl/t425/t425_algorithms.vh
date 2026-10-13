// Include inside each module body: these are module-local selector values.
// There is deliberately no global preprocessor guard, so every module gets
// its own constants even when multiple modules share one compilation unit.
/* verilator lint_off UNUSEDPARAM */
localparam integer SHIFTER_SERIAL = 0;
localparam integer SHIFTER_BARREL = 1;
localparam integer MULTIPLIER_SHIFT_ADD = 0;
localparam integer MULTIPLIER_BOOTH_RADIX4 = 1;
localparam integer MULTIPLIER_INFERRED_DSP = 2;
localparam integer DIVIDER_NONRESTORING = 0;
localparam integer DIVIDER_NONRESTORING_2BIT = 1;
localparam integer DIVIDER_NONRESTORING_4BIT = 2;
localparam integer CRC_SERIAL = 0;
localparam integer CRC_PARALLEL = 1;
localparam integer NORMALIZER_SERIAL = 0;
localparam integer NORMALIZER_CLZ_BARREL = 1;
localparam integer BITCOUNTER_SERIAL = 0;
localparam integer BITCOUNTER_PARALLEL = 1;
localparam integer MOVE2D_T425 = 0;
localparam integer MOVE2D_FAST = 1;
// Zero is reserved for the future authentic T425 pin controller.
// Native ports and the historical zero-read placeholder are explicit choices.
localparam integer MEMORY_T425 = 0;
localparam integer MEMORY_NATIVE = 1;
localparam integer MEMORY_LEGACY_STUB = 2;
/* verilator lint_on UNUSEDPARAM */
