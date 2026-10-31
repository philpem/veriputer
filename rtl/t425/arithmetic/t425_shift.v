// Logical single-word shift, selectable between fast and counted timing.
// The value semantics follow t414b.occ 1375–1399 (zero-fill; >=32 gives zero).
// ACWG 5.3.7 describes one cycle per bit plus instruction overhead. The
// accurate interface includes the start and completion edges: count+2 edges.
`default_nettype none

module t425_shift #(
    parameter integer SHIFT_ALGORITHM = SHIFTER_SERIAL,
    parameter integer VALUE_WIDTH = 32
)(
    input  wire        clk_i,
    input  wire        rst_i,  // synchronous, active-high
    input  wire        start_i,
    input  wire [31:0] count_i,
    input  wire [VALUE_WIDTH-1:0] value_i,
    input  wire        right_i,
    output wire [VALUE_WIDTH-1:0] result_o,
    output wire        done_o
);
    `include "t425_algorithms.vh"

    generate
        if (SHIFT_ALGORITHM == SHIFTER_SERIAL) begin : g_counted
            reg        busy_q;
            reg        right_q;
            reg [31:0] remaining_q;
            reg [VALUE_WIDTH-1:0] result_q;

            assign result_o = result_q;
            // Ready before the completion edge, so a core can commit on
            // that edge without another register adding a latency cycle.
            // For count zero this becomes high immediately after start.
            assign done_o = busy_q && (remaining_q == 32'd0);
            always @(posedge clk_i) begin
                if (rst_i) begin
                    busy_q      <= 1'b0;
                    right_q     <= 1'b0;
                    remaining_q <= 32'd0;
                    result_q    <= {VALUE_WIDTH{1'b0}};
                end else if (busy_q) begin
                    // Never truncate the count or stop when the value is
                    // zero: the full unsigned count determines latency.
                    if (remaining_q != 32'd0) begin
                        result_q <= right_q ? {1'b0, result_q[VALUE_WIDTH-1:1]} :
                                               {result_q[VALUE_WIDTH-2:0], 1'b0};
                        remaining_q <= remaining_q - 32'd1;
                    end else begin
                        busy_q <= 1'b0;
                    end
                end else if (start_i) begin
                    busy_q      <= 1'b1;
                    right_q     <= right_i;
                    remaining_q <= count_i;
                    result_q    <= value_i;
                end
            end
        end else if (SHIFT_ALGORITHM == SHIFTER_BARREL) begin : g_fast
            reg [VALUE_WIDTH-1:0] result_q;
            reg        done_q;
            assign result_o = result_q;
            assign done_o = done_q;
            always @(posedge clk_i) begin
                if (rst_i) begin
                    result_q <= {VALUE_WIDTH{1'b0}};
                    done_q   <= 1'b0;
                end else begin
                    done_q <= start_i;
                    if (start_i) begin
                        // Explicit width guard avoids count truncation and
                        // makes count32 and larger a zero result in fast mode.
                        result_q <= (count_i < VALUE_WIDTH) ?
                                    (right_i ? value_i >> count_i :
                                               value_i << count_i) : {VALUE_WIDTH{1'b0}};
                    end
                end
            end
        end
        else begin : g_invalid_algorithm
            invalid_shift_algorithm invalid_configuration();
        end
    endgenerate
endmodule

`default_nettype wire
