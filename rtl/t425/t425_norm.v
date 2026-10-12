// Normalize unsigned B:A (t414b.occ 1870-1888). No Error/Halt side effects.
// The serial implementation has a word-zero shortcut, then one bit per edge.
// result/count become ready before the core completion edge. Padding to the
// reference instruction budget belongs to the core, not the arithmetic block.
`default_nettype none
module t425_norm #(
    parameter integer NORM_ALGORITHM = NORMALIZER_SERIAL
)(
    input wire clk_i,
    input wire rst_i, // synchronous, active-high
    input wire start_i,
    input wire [31:0] a_i,
    input wire [31:0] b_i,
    output wire [63:0] result_o,
    output wire [6:0] count_o,
    output wire done_o
);
    `include "t425_algorithms.vh"
    generate
        if (NORM_ALGORITHM == NORMALIZER_SERIAL) begin : g_serial
            reg busy_q;
            reg [63:0] result_q;
            reg [6:0] count_q;
            assign result_o = result_q;
            assign count_o = count_q;
            assign done_o = busy_q && (result_q[63] || count_q == 7'd64);
            always @(posedge clk_i) begin
                if (rst_i) begin
                    busy_q <= 1'b0;
                    result_q <= 64'd0;
                    count_q <= 7'd0;
                end else if (busy_q) begin
                    // Requests, including one on the completion edge, are
                    // ignored while busy. Zero keeps both words unchanged.
                    if (done_o) busy_q <= 1'b0;
                    else begin
                        result_q <= {result_q[62:0], 1'b0};
                        count_q <= count_q + 7'd1;
                    end
                end else if (start_i) begin
                    busy_q <= 1'b1;
                    if (b_i != 32'd0) begin
                        result_q <= {b_i, a_i};
                        count_q <= 7'd0;
                    end else if (a_i != 32'd0) begin
                        // Skip the empty upper word without a barrel shifter.
                        result_q <= {a_i, 32'd0};
                        count_q <= 7'd32;
                    end else begin
                        result_q <= 64'd0;
                        count_q <= 7'd64;
                    end
                end
            end
        end else if (NORM_ALGORITHM == NORMALIZER_CLZ_BARREL) begin : g_clz_barrel
            reg [6:0] count;
            reg found;
            wire [63:0] pair = {b_i, a_i};
            integer i;
            always @* begin
                count = 7'd64;
                found = 1'b0;
                for (i = 63; i >= 0; i = i - 1) begin
                    if (!found && pair[i]) begin
                        count = 7'd63 - i[6:0];
                        found = 1'b1;
                    end
                end
            end
            // This branch is combinational so decode can commit in one edge.
            assign result_o = {b_i, a_i} << count;
            assign count_o = count;
            assign done_o = start_i;
            // The serial-only interface clocks are intentionally unused here.
            wire unused_inputs = &{1'b0, clk_i, rst_i};
        end else begin : g_invalid_algorithm
            invalid_norm_algorithm invalid_configuration();
        end
    endgenerate
endmodule
`default_nettype wire
