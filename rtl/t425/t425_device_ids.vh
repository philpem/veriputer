// Include inside every processor module body, without a global guard.
// Family allocations: IMS T400 datasheet (July 1995), p. 63, table 11.3.
// A/B/C/G suffixes follow ISPY's decimal-family + letter convention;
// selecting an identity does not emulate a silicon revision's behaviour.
// tools/device_ids.py reads these literals as the common source of values.
/* verilator lint_off UNUSEDPARAM */
localparam [31:0] DEVICE_ID_T425_MIN = 32'd0;
localparam [31:0] DEVICE_ID_T425_MAX = 32'd9;
localparam [31:0] DEVICE_ID_T805_MIN = 32'd10;
localparam [31:0] DEVICE_ID_T805_MAX = 32'd19;
localparam [31:0] DEVICE_ID_T225_MIN = 32'd40;
localparam [31:0] DEVICE_ID_T225_MAX = 32'd49;
localparam [31:0] DEVICE_ID_T400_MIN = 32'd50;
localparam [31:0] DEVICE_ID_T400_MAX = 32'd59;
localparam [31:0] DEVICE_ID_T425_A = 32'd0;
localparam [31:0] DEVICE_ID_T425_B = 32'd1;
localparam [31:0] DEVICE_ID_T425_C = 32'd2;
localparam [31:0] DEVICE_ID_T805_G = 32'd16;
/* verilator lint_on UNUSEDPARAM */
