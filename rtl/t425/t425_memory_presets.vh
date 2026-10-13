/* verilator lint_off UNUSEDPARAM */
// Module-local configuration selectors; include in the controller body.
// Static selection skips authentic strap/ROM configuration and reset delays.
localparam integer MEMORY_CONFIG_PINS = 0;
localparam integer MEMORY_CONFIG_PRESET = 1;
localparam integer MEMORY_CONFIG_PARAMETERS = 2;
localparam integer MEMORY_PRESET_MEMNOTWR_D0 = 0;
localparam integer MEMORY_PRESET_MEMNOTRF_D1 = 1;
localparam integer MEMORY_PRESET_MEMAD2 = 2;
localparam integer MEMORY_PRESET_MEMAD3 = 3;
localparam integer MEMORY_PRESET_MEMAD4 = 4;
localparam integer MEMORY_PRESET_MEMAD5 = 5;
localparam integer MEMORY_PRESET_MEMAD6 = 6;
localparam integer MEMORY_PRESET_MEMAD7 = 7;
localparam integer MEMORY_PRESET_MEMAD8 = 8;
localparam integer MEMORY_PRESET_MEMAD9 = 9;
localparam integer MEMORY_PRESET_MEMAD10 = 10;
localparam integer MEMORY_PRESET_MEMAD11 = 11;
localparam integer MEMORY_PRESET_MEMAD12 = 12;
localparam integer MEMORY_PRESET_MEMAD13 = 13;
localparam integer MEMORY_PRESET_MEMAD14 = 14;
localparam integer MEMORY_PRESET_MEMAD15 = 15;
localparam integer MEMORY_PRESET_MEMAD31 = 31;
/* verilator lint_on UNUSEDPARAM */
// T1..T6: six 3-bit physical Tm counts; S1..S4: four 5-bit
// coefficients; early-write, refresh-enable, seven-bit ClockIn interval.
// Reference: IMS T425 datasheet table 5.9, printed page 32.
function [46:0] memory_preset_fields;
    input integer preset;
    begin
        case (preset)
            0: memory_preset_fields = {3'd1, 3'd1, 3'd1, 3'd1, 3'd1, 3'd1, 5'd30, 5'd1, 5'd3, 5'd5, 1'b0, 1'b1, 7'd72};
            1: memory_preset_fields = {3'd1, 3'd2, 3'd1, 3'd1, 3'd1, 3'd2, 5'd30, 5'd1, 5'd2, 5'd7, 1'b0, 1'b1, 7'd72};
            2: memory_preset_fields = {3'd1, 3'd2, 3'd1, 3'd1, 3'd2, 3'd3, 5'd30, 5'd1, 5'd2, 5'd7, 1'b0, 1'b1, 7'd72};
            3: memory_preset_fields = {3'd2, 3'd3, 3'd1, 3'd1, 3'd2, 3'd3, 5'd30, 5'd1, 5'd3, 5'd8, 1'b0, 1'b1, 7'd72};
            4: memory_preset_fields = {3'd1, 3'd1, 3'd1, 3'd1, 3'd1, 3'd1, 5'd3, 5'd1, 5'd2, 5'd3, 1'b1, 1'b1, 7'd72};
            5: memory_preset_fields = {3'd1, 3'd1, 3'd2, 3'd1, 3'd2, 3'd1, 5'd5, 5'd1, 5'd2, 5'd3, 1'b1, 1'b1, 7'd72};
            6: memory_preset_fields = {3'd2, 3'd1, 3'd2, 3'd1, 3'd3, 3'd1, 5'd6, 5'd1, 5'd2, 5'd3, 1'b1, 1'b1, 7'd72};
            7: memory_preset_fields = {3'd2, 3'd2, 3'd2, 3'd1, 3'd3, 3'd2, 5'd7, 5'd1, 5'd3, 5'd4, 1'b1, 1'b1, 7'd72};
            8: memory_preset_fields = {3'd1, 3'd1, 3'd1, 3'd1, 3'd1, 3'd1, 5'd30, 5'd1, 5'd2, 5'd3, 1'b1, 1'b0, 7'd0};
            9: memory_preset_fields = {3'd1, 3'd1, 3'd2, 3'd1, 3'd2, 3'd1, 5'd30, 5'd2, 5'd5, 5'd9, 1'b1, 1'b0, 7'd0};
            10: memory_preset_fields = {3'd2, 3'd2, 3'd2, 3'd2, 3'd4, 3'd2, 5'd30, 5'd2, 5'd3, 5'd8, 1'b0, 1'b1, 7'd72};
            11: memory_preset_fields = {3'd3, 3'd3, 3'd3, 3'd3, 3'd3, 3'd3, 5'd30, 5'd2, 5'd4, 5'd13, 1'b0, 1'b1, 7'd72};
            12: memory_preset_fields = {3'd1, 3'd1, 3'd2, 3'd1, 3'd2, 3'd1, 5'd4, 5'd1, 5'd2, 5'd3, 1'b1, 1'b1, 7'd72};
            13: memory_preset_fields = {3'd2, 3'd1, 3'd2, 3'd1, 3'd2, 3'd2, 5'd5, 5'd1, 5'd2, 5'd3, 1'b1, 1'b1, 7'd72};
            14: memory_preset_fields = {3'd2, 3'd2, 3'd2, 3'd1, 3'd3, 3'd2, 5'd6, 5'd1, 5'd3, 5'd4, 1'b1, 1'b1, 7'd72};
            15: memory_preset_fields = {3'd2, 3'd1, 3'd2, 3'd3, 3'd3, 3'd3, 5'd8, 5'd1, 5'd2, 5'd3, 1'b1, 1'b1, 7'd72};
            31: memory_preset_fields = {3'd4, 3'd4, 3'd4, 3'd4, 3'd4, 3'd4, 5'd31, 5'd30, 5'd30, 5'd18, 1'b0, 1'b1, 7'd72};
            default: memory_preset_fields = 47'b0;
        endcase
    end
endfunction
