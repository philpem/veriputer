// CRC feedback shift over {state:data}, MSB first (ACWG 8.2 / F.4).
// state_i is old B, data_i old A, generator_i old C. Byte mode uses the
// most-significant data byte. The core applies A=C=result, B=old generator.
// Algorithm 0 uses one shift register step per bit and a completion overhead
// edge: start + 8/32 steps + overhead + core completion = 11/35 edges.
// Algorithm 1 exposes a combinational result for a single decode-edge commit.
`default_nettype none

module t425_crc #(
    parameter integer CRC_ALGORITHM = CRC_SERIAL
)(
    // The parallel algorithm deliberately needs no clocked state.
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire        clk_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire        rst_i,  // synchronous active-high for serial state
    input  wire        start_i,
    input  wire [31:0] state_i,
    input  wire [31:0] data_i,
    input  wire [31:0] generator_i,
    input  wire        byte_i,
    output wire [31:0] result_o,
    output wire        done_o
);
    `include "t425_algorithms.vh"

    generate
        if (CRC_ALGORITHM == CRC_PARALLEL) begin : g_parallel
            function [31:0] crc_parallel;
                input [31:0] state;
                input [31:0] data;
                input [31:0] generator;
                input        byte_mode;
                integer bit_index;
                reg [31:0] crc, word;
                reg feedback;
                begin
                    crc = state;
                    word = data;
                    for (bit_index = 0; bit_index < 32; bit_index = bit_index + 1) begin
                        if (!byte_mode || (bit_index < 8)) begin
                            feedback = crc[31];
                            crc = {crc[30:0], word[31]};
                            if (feedback) crc = crc ^ generator;
                            word = {word[30:0], 1'b0};
                        end
                    end
                    crc_parallel = crc;
                end
            endfunction
            assign result_o = crc_parallel(state_i, data_i, generator_i, byte_i);
            assign done_o = start_i && !rst_i;
        end else if (CRC_ALGORITHM == CRC_SERIAL) begin : g_serial
            reg        busy_q;
            reg        finish_q;
            reg [5:0]  remaining_q;
            reg [31:0] crc_q;
            reg [31:0] data_q;
            reg [31:0] generator_q;
            wire [31:0] shifted = {crc_q[30:0], data_q[31]};
            wire [31:0] next_crc = shifted ^ (crc_q[31] ? generator_q : 32'd0);

            assign result_o = crc_q;
            // This readiness level is consumed on the next core commit edge.
            assign done_o = busy_q && finish_q;
            always @(posedge clk_i) begin
                if (rst_i) begin
                    busy_q      <= 1'b0;
                    finish_q    <= 1'b0;
                    remaining_q <= 6'd0;
                    crc_q       <= 32'd0;
                    data_q      <= 32'd0;
                    generator_q <= 32'd0;
                end else if (busy_q) begin
                    // Ignore new starts, including the completion edge.
                    if (remaining_q != 6'd0) begin
                        crc_q       <= next_crc;
                        data_q      <= {data_q[30:0], 1'b0};
                        remaining_q <= remaining_q - 6'd1;
                    end else if (!finish_q) begin
                        finish_q <= 1'b1;
                    end else begin
                        busy_q   <= 1'b0;
                        finish_q <= 1'b0;
                    end
                end else if (start_i) begin
                    busy_q      <= 1'b1;
                    finish_q    <= 1'b0;
                    remaining_q <= byte_i ? 6'd8 : 6'd32;
                    crc_q       <= state_i;
                    data_q      <= data_i;
                    generator_q <= generator_i;
                end
            end
        end else begin : g_invalid_algorithm
            invalid_crc_algorithm invalid_configuration();
        end
    endgenerate
endmodule

`default_nettype wire
