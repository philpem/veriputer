// BITCNT: add the number of set bits to the unsigned accumulator (modulo 2^32).
// ACWG F.4, printed p148: A'=B+popcount(A), B'=C; retain silicon's C.
`default_nettype none
module t425_bitcnt #(
    parameter integer BITCNT_ALGORITHM = BITCOUNTER_SERIAL
)(
    input wire clk_i,
    input wire rst_i,
    input wire start_i,
    input wire [31:0] value_i,
    input wire [31:0] add_i,
    output wire [31:0] result_o,
    output wire done_o
);
    `include "t425_algorithms.vh"
    generate
        if (BITCNT_ALGORITHM == BITCOUNTER_SERIAL) begin : g_serial
            reg busy_q;
            reg [31:0] value_q;
            reg [31:0] sum_q;
            // The last bit contributes combinationally BEFORE its consume
            // edge. The core commits on that edge: decode + bit_length clocks.
            wire [31:0] next_sum = sum_q + {31'd0, value_q[0]};
            assign done_o = !rst_i && (busy_q ? (value_q[31:1] == 31'd0) :
                            (start_i && (value_i == 32'd0)));
            assign result_o = busy_q ? next_sum :
                              ((!rst_i && start_i && (value_i == 32'd0)) ? add_i : sum_q);
            always @(posedge clk_i) begin
                if (rst_i) begin
                    busy_q <= 1'b0;
                    value_q <= 32'd0;
                    sum_q <= 32'd0;
                end else if (busy_q) begin
                    // Shift one bit per clock, including the retiring bit.
                    // New requests are ignored through the completion edge.
                    value_q <= {1'b0, value_q[31:1]};
                    sum_q <= next_sum;
                    if (value_q[31:1] == 31'd0) busy_q <= 1'b0;
                end else if (start_i) begin
                    busy_q <= (value_i != 32'd0);
                    value_q <= value_i;
                    sum_q <= add_i;
                end
            end
        end else if (BITCNT_ALGORITHM == BITCOUNTER_PARALLEL) begin : g_parallel
            // Five balanced adder levels: 32 bits -> 16 pairs -> 8 nibbles
            // -> 4 bytes -> 2 halfwords -> one six-bit count. No serial chain.
            wire [1:0] pair_count [0:15];
            wire [2:0] nibble_count [0:7];
            wire [3:0] byte_count [0:3];
            wire [4:0] half_count [0:1];
            wire [5:0] count;
            genvar k;
            for (k=0; k<16; k=k+1) begin : g_pair
                assign pair_count[k] = {1'b0, value_i[2*k]} + {1'b0, value_i[2*k+1]};
            end
            for (k=0; k<8; k=k+1) begin : g_nibble
                assign nibble_count[k] = {1'b0, pair_count[2*k]} + {1'b0, pair_count[2*k+1]};
            end
            for (k=0; k<4; k=k+1) begin : g_byte
                assign byte_count[k] = {1'b0, nibble_count[2*k]} + {1'b0, nibble_count[2*k+1]};
            end
            for (k=0; k<2; k=k+1) begin : g_half
                assign half_count[k] = {1'b0, byte_count[2*k]} + {1'b0, byte_count[2*k+1]};
            end
            assign count = {1'b0, half_count[0]} + {1'b0, half_count[1]};
            assign result_o = add_i + {26'd0, count};
            assign done_o = start_i && !rst_i;
            // This combinational implementation has no request state.
            wire unused_clock = clk_i;
        end else begin : g_invalid_algorithm
            invalid_bitcnt_algorithm invalid_configuration();
        end
    endgenerate
endmodule
`default_nettype wire
