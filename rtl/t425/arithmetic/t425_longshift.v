// Unsigned C:B long shifts, selectable serial word-skip or combinational barrel.
// t414b.occ 1890-1919 specifies 0..64; measured T425A returns low/high/high.
// Counts above 64 clear the result under the project's compatibility policy.
// The serial block performs a 32-bit word transfer at capture for counts>=32,
// then shifts once per clock. Reference instruction overhead belongs in core.
`default_nettype none
module t425_longshift #(
    parameter integer SHIFT_ALGORITHM = SHIFTER_SERIAL
)(
    // The clock is unused when only the combinational barrel branch exists.
    /* verilator lint_off UNUSEDSIGNAL */
    input wire clk_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input wire rst_i,
    input wire start_i,
    input wire [31:0] count_i,
    input wire [63:0] value_i,
    input wire right_i,
    output wire [63:0] result_o,
    output wire done_o
);
    `include "t425_algorithms.vh"
    generate
        if (SHIFT_ALGORITHM == SHIFTER_SERIAL) begin : g_serial
            reg busy_q;
            reg right_q;
            reg [5:0] remaining_q;
            reg [63:0] value_q;
            assign result_o = value_q;
            assign done_o = busy_q && (remaining_q == 6'd0);
            always @(posedge clk_i) begin
                if (rst_i) begin
                    busy_q <= 1'b0;
                    right_q <= 1'b0;
                    remaining_q <= 6'd0;
                    value_q <= 64'd0;
                end else if (busy_q) begin
                    // Ignore starts throughout an operation, including commit.
                    if (remaining_q == 6'd0) begin
                        busy_q <= 1'b0;
                    end else begin
                        value_q <= right_q ? {1'b0, value_q[63:1]} :
                                             {value_q[62:0], 1'b0};
                        remaining_q <= remaining_q - 6'd1;
                    end
                end else if (start_i) begin
                    busy_q <= 1'b1;
                    right_q <= right_i;
                    if (count_i > 32'd64) begin
                        value_q <= 64'd0;
                        remaining_q <= 6'd0;
                    end else if (count_i >= 32'd32) begin
                        value_q <= right_i ? {32'd0, value_i[63:32]} :
                                              {value_i[31:0], 32'd0};
                        // Count64 must retain 32 further iterations.
                        remaining_q <= count_i[5:0] - 6'd32;
                    end else begin
                        value_q <= value_i;
                        remaining_q <= count_i[5:0];
                    end
                end
            end
        end else if (SHIFT_ALGORITHM == SHIFTER_BARREL) begin : g_barrel
            // The core commits this combinational value on accepted decode.
            // No state or artificial timing delay is needed for the fast path.
            assign result_o = rst_i ? 64'd0 : (count_i <= 32'd64 ?
                (right_i ? value_i >> count_i[6:0] : value_i << count_i[6:0]) : 64'd0);
            assign done_o = start_i && !rst_i;
        end else begin : g_invalid_algorithm
            invalid_shift_algorithm invalid_configuration();
        end
    endgenerate
endmodule
`default_nettype wire
