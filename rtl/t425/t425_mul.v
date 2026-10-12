// Iterative unsigned 32x32+32 multiplier, with optional signed short operand.
// start_i is sampled on the accepted decode edge. Full-width completion is
// visible before the 32nd iteration edge, allowing a core commit on that edge.
// short_i scans abs(b_i); its signed product is used by PROD's low-word result.
// No instruction timing padding belongs here. Reset cancels an active request.
`default_nettype none
module t425_mul (
    input wire clk_i,
    input wire rst_i,
    input wire start_i,
    input wire [31:0] a_i,
    input wire [31:0] b_i,
    input wire [31:0] add_i,
    input wire short_i,
    output wire [63:0] product_o,
    output wire done_o
);
    reg busy_q;
    reg short_q;
    reg negate_q;
    reg [5:0] remaining_q;
    reg [63:0] acc_q;
    reg [63:0] addend_q;
    reg [31:0] multiplier_q;
    reg [63:0] result_q;
    wire [63:0] final_sum = acc_q + (multiplier_q[0] ? addend_q : 64'd0);
    wire [63:0] signed_sum = negate_q ? (~final_sum + 64'd1) : final_sum;
    // Zero short operands still have a completion edge immediately after start.
    assign done_o = busy_q && (short_q ? (multiplier_q <= 32'd1)
                                               : (remaining_q == 6'd1));
    assign product_o = done_o ? signed_sum : result_q;

    always @(posedge clk_i) begin
        if (rst_i) begin
            busy_q <= 1'b0;
            short_q <= 1'b0;
            negate_q <= 1'b0;
            remaining_q <= 6'd0;
            acc_q <= 64'd0;
            addend_q <= 64'd0;
            multiplier_q <= 32'd0;
            result_q <= 64'd0;
        end else if (busy_q) begin
            // Ignore new requests until this operation has completed.
            if (done_o) begin
                result_q <= signed_sum;
                busy_q <= 1'b0;
            end else begin
                acc_q <= final_sum;
                addend_q <= addend_q << 1;
                multiplier_q <= multiplier_q >> 1;
                remaining_q <= remaining_q - 6'd1;
            end
        end else if (start_i) begin
            busy_q <= 1'b1;
            short_q <= short_i;
            negate_q <= short_i && b_i[31];
            remaining_q <= 6'd32;
            acc_q <= {32'd0, add_i};
            addend_q <= {32'd0, a_i};
            multiplier_q <= (short_i && b_i[31]) ? (~b_i + 32'd1) : b_i;
        end
    end
endmodule
`default_nettype wire
