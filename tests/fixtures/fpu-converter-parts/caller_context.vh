// Unchanged original control from unpack completion to first extraction.
        result_o = source_double_i ? a_i : {32'd0, a_i[31:0]};
        error_o = 1'b0;
        target_double = source_double_i;
        rounded = 64'd0;
        integer_value = 64'd0;
        packed_value = 64'd0;
        packed_exponent = 64'd0;
        magnitude_mask = 64'd0;
        rebased = 8'd0;
        guard_bit = 1'b0;
        sticky_bit = 1'b0;
        inexact = 1'b0;
        increment = 1'b0;
        overflow = 1'b0;
        target_fraction = 23;
        target_bias = 127;
        leading = 0;
        leading_exponent = 0;
        quantum = 0;
        shift_count = 0;
        rounded_exponent = 0;

        if (op_i == Absolute) begin
            result_o = source_double_i ? {1'b0, a_i[62:0]} :
                                        {33'd0, a_i[30:0]};
            error_o = nonfinite;
        end else if (op_i == NoRound) begin
            // This instruction is specified for REAL64. Raw exponent
            // rebiasing wraps to eight bits, including nonfinite/subnormal
            // inputs outside its useful domain (observed TVS1 policy).
            // Low eight bits of (exponent - 896): 896 modulo 256 is 128.
            rebased = a_i[59:52] - 8'd128;
            if (a_i[62:52] == 0) rebased = 8'd0;
            result_o = {32'd0, a_i[63], rebased, a_i[51:29]};
            if (a_i[62:0] == 0) result_o = {32'd0, a_i[63], 31'd0};
        end else if (op_i == TruncStore) begin
            // ACWG's removed range precondition permits unbounded truncation
            // followed by low-word extraction. T805G rounds negative fractions
            // down (floor), independently of Round_Mode. Nonfinite -> zero without a
            // new error is a T805 TVS1 compatibility policy.
            integer_value = significand;
            if (exponent2 >= 32 || exponent2 <= -64) integer_value = 64'd0;
            else if (exponent2 >= 0) integer_value = significand << exponent2;
            else integer_value = significand >> (-exponent2);
            if (sign_value && exponent2 < 0 &&
                ((exponent2 <= -64) ? (|significand) :
                 (|(significand << (64 + exponent2)))))
                integer_value = integer_value + 64'd1;
            if (sign_value) integer_value = (~integer_value) + 64'd1;
            result_o = nonfinite ? 64'd0 : {32'd0, integer_value[31:0]};
        end else if (op_i == Check32 || op_i == Check64) begin
            error_o = nonfinite || outside_integer(significand, exponent2,
                                                   sign_value, op_i == Check32 ? 31 : 63);
        end else if ((op_i == Integral || op_i == RoundCheck32) && nonfinite) begin
            error_o = 1'b1;
        end else if (op_i == Convert && nonfinite) begin
            error_o = 1'b1;
            if (source_double_i == target_double_i) begin
                result_o = source_double_i ? a_i : {32'd0, a_i[31:0]};
            end else if (target_double_i) begin
                result_o = {a_i[31], 11'h7ff, a_i[22:0], 29'd0};
            end else if (nan_value) begin
                // ACWG 7.9: every REAL64 NaN becomes this positive REAL32
                // NaN; retain neither its sign nor its original payload.
                result_o = 64'h000000007f820000;
            end else begin
                result_o = {32'd0, a_i[63], 8'hff, 23'd0};
            end
        end else if (op_i == IntLoad || op_i == Convert ||
                     op_i == Integral || op_i == RoundCheck32) begin
            target_double = (op_i == IntLoad || op_i == Convert) ?
                            target_double_i : source_double_i;
            if (op_i == IntLoad) begin
                sign_value = !unsigned_i && a_i[31];
                significand = {32'd0, a_i[31:0]};
                if (sign_value) significand = {32'd0, (~a_i[31:0]) + 32'd1};
                exponent2 = 0;
            end else if ((op_i == Integral || op_i == RoundCheck32) && exponent2 < 0) begin
                // Round to an integer first, retaining the original zero sign.
                shift_count = -exponent2;
