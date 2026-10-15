// T805 nonfinite and invalid arithmetic resolver. ACWG appendix G defines
// the abstract operations; payload/sign conventions here follow the T805G
// TVS observations recorded by tools/fp_ops.py. Error is a new cause: the
// owner preserves the architectural sticky FP_Error. Binary operations
// compute FB op FA; scale examines FA alone. No operand is quieted merely
// by selecting its NaN payload.
module t805_fp_special (
    input wire [2:0] op_i,
    input wire [63:0] a_i,
    input wire [63:0] b_i,
    input wire double_i,
    output reg handled_o,
    output reg [63:0] result_o,
    output reg error_o
);
    wire sign_a = double_i ? a_i[63] : a_i[31];
    wire sign_b = double_i ? b_i[63] : b_i[31];
    // Align fractions at their most significant bit so comparisons and
    // invalid-result constants share one representation for both formats.
    wire [51:0] fraction_a = double_i ? a_i[51:0] : {a_i[22:0], 29'd0};
    wire [51:0] fraction_b = double_i ? b_i[51:0] : {b_i[22:0], 29'd0};
    wire special_a = double_i ? (&a_i[62:52]) : (&a_i[30:23]);
    wire special_b = double_i ? (&b_i[62:52]) : (&b_i[30:23]);
    wire nan_a = special_a && (|fraction_a);
    wire nan_b = special_b && (|fraction_b);
    wire infinity_a = special_a && !(|fraction_a);
    wire infinity_b = special_b && !(|fraction_b);
    wire zero_a = double_i ? !(|a_i[62:0]) : !(|a_i[30:0]);
    wire zero_b = double_i ? !(|b_i[62:0]) : !(|b_i[30:0]);
    wire effective_sign_a = sign_a ^ (op_i == 3'd1);

    reg sign_result;
    reg [51:0] fraction_result;
    reg zero_result;
    always @* begin
        handled_o = 1'b0;
        result_o = 64'd0;
        error_o = 1'b0;
        sign_result = 1'b0;
        fraction_result = 52'd0;
        zero_result = 1'b0;
        if (op_i == 3'd4) begin
            if (special_a) begin
                handled_o = 1'b1;
                error_o = 1'b1;
                result_o = double_i ? a_i : {32'd0, a_i[31:0]};
            end
        end else if (op_i == 3'd5) begin
            if (nan_a || special_a || (sign_a && !zero_a)) begin
                handled_o = 1'b1;
                error_o = 1'b1;
                if (nan_a || !sign_a)
                    result_o = double_i ? a_i : {32'd0, a_i[31:0]};
                else
                    result_o = double_i ? 64'h7ff0800000000000 : 64'h7f840000;
            end
        end else begin
            if (nan_a || nan_b) begin
                handled_o = 1'b1;
                // Larger payload wins; equal payloads select FB.
                if (nan_a && (!nan_b || fraction_a > fraction_b)) begin
                    fraction_result = fraction_a;
                    sign_result = effective_sign_a;
                end else begin
                    fraction_result = fraction_b;
                    sign_result = sign_b;
                end
                if ((op_i == 3'd2) || (op_i == 3'd3))
                    sign_result = sign_a ^ sign_b;
            end else begin
                case (op_i)
                    3'd0, 3'd1: if (infinity_a || infinity_b) begin
                        handled_o = 1'b1;
                        if (infinity_a && infinity_b &&
                                           (effective_sign_a != sign_b))
                            fraction_result = 52'h1000000000000;
                        else sign_result = infinity_b ? sign_b : effective_sign_a;
                    end
                    3'd2: if (infinity_a || infinity_b) begin
                        handled_o = 1'b1;
                        if ((infinity_a && zero_b) || (infinity_b && zero_a))
                            fraction_result = 52'h2000000000000;
                        else sign_result = sign_a ^ sign_b;
                    end
                    3'd3: begin
                        if (zero_a && zero_b) begin
                            handled_o = 1'b1;
                            fraction_result = 52'h8000000000000;
                        end else if (infinity_a && infinity_b) begin
                            handled_o = 1'b1;
                            fraction_result = 52'h4000000000000;
                        end else if (infinity_b || zero_a) begin
                            handled_o = 1'b1;
                            sign_result = sign_a ^ sign_b;
                        end else if (infinity_a) begin
                            handled_o = 1'b1;
                            zero_result = 1'b1;
                            sign_result = sign_a ^ sign_b;
                        end
                    end
                    3'd6: begin
                        if (infinity_b) begin
                            handled_o = 1'b1;
                            fraction_result = 52'h0080000000000;
                        end else if (zero_a) begin
                            handled_o = 1'b1;
                            fraction_result = 52'h0040000000000;
                        end else if (infinity_a) begin
                            handled_o = 1'b1;
                            // A finite dividend is returned unchanged.
                            // The general pack below is bypassed here.
                            zero_result = 1'b1;
                        end
                    end
                    default: begin end
                endcase
            end
            if (handled_o) begin
                error_o = 1'b1;
                if (zero_result)
                    result_o = double_i ? {sign_result, 63'd0} :
                                          {32'd0, sign_result, 31'd0};
                else
                    result_o = double_i ? {sign_result, 11'h7ff, fraction_result} :
                        {32'd0, sign_result, 8'hff, fraction_result[51:29]};
                if ((op_i == 3'd6) && infinity_a && !infinity_b && !nan_b)
                    result_o = double_i ? b_i : {32'd0, b_i[31:0]};
            end
        end
    end
endmodule
