// Frozen staged prepare control, through the first positive shift caller.
direct_result = source_double_i ? a_i : {32'd0, a_i[31:0]};
direct_error = 1'b0;
pack_required = 1'b0;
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
shift_count = 0;
if (op_i == Absolute) begin
    direct_result = source_double_i ? {1'b0, a_i[62:0]} : {33'd0, a_i[30:0]};
    direct_error = nonfinite;
end else if (op_i == NoRound) begin
    rebased = a_i[59:52] - 8'd128;
    if (a_i[62:52] == 0) rebased = 8'd0;
    direct_result = {32'd0, a_i[63], rebased, a_i[51:29]};
    if (a_i[62:0] == 0) direct_result = {32'd0, a_i[63], 31'd0};
end else if (op_i == TruncStore) begin
    integer_value = significand;
    if (exponent2 >= 32 || exponent2 <= -64) integer_value = 64'd0;
    else if (exponent2 >= 0) integer_value = significand << exponent2;
    else integer_value = significand >> (-exponent2);
    if (sign_value && exponent2 < 0 &&
        ((exponent2 <= -64) ? (|significand) : (|(significand << (64 + exponent2)))))
        integer_value = integer_value + 64'd1;
    if (sign_value) integer_value = (~integer_value) + 64'd1;
    direct_result = nonfinite ? 64'd0 : {32'd0, integer_value[31:0]};
end else if (op_i == Check32 || op_i == Check64) begin
    direct_error = nonfinite || outside_integer(significand, exponent2,
        sign_value, op_i == Check32 ? 31 : 63);
end else if ((op_i == Integral || op_i == RoundCheck32) && nonfinite) begin
    direct_error = 1'b1;
end else if (op_i == Convert && nonfinite) begin
    direct_error = 1'b1;
    if (source_double_i == target_double_i) begin
        direct_result = source_double_i ? a_i : {32'd0, a_i[31:0]};
    end else if (target_double_i) begin
        direct_result = {a_i[31], 11'h7ff, a_i[22:0], 29'd0};
    end else if (nan_value) begin
        direct_result = 64'h000000007f820000;
    end else begin
        direct_result = {32'd0, a_i[63], 8'hff, 23'd0};
    end
end else if ((op_i == Integral || op_i == RoundCheck32) && !extended_i) begin
    packed_value = numeric_data & (numeric_double ?
        64'h7fffffffffffffff : 64'h000000007fffffff);
    if (exponent_field < source_bias) begin
        inexact = |packed_value;
        guard_bit = exponent_field == source_bias - 1;
        sticky_bit = |(numeric_data & fraction_mask);
        increment = (round_i == 0 && guard_bit && sticky_bit) ||
            (round_i == 2 && !sign_value && inexact) ||
            (round_i == 3 && sign_value && inexact);
        packed_value = increment ? (numeric_double ?
            64'h3ff0000000000000 : 64'h000000003f800000) : 64'd0;
    end else if (exponent2 < 0) begin
        shift_count = -exponent2;
        magnitude_mask = (64'd1 << shift_count) - 64'd1;
        guard_bit = |(packed_value & (64'd1 << (shift_count - 1)));
        sticky_bit = |(packed_value & (magnitude_mask >> 1));
        inexact = guard_bit || sticky_bit;
        increment = (round_i == 0 && guard_bit &&
            (sticky_bit || |(packed_value & (64'd1 << shift_count)))) ||
            (round_i == 2 && !sign_value && inexact) ||
            (round_i == 3 && sign_value && inexact);
        packed_value = (packed_value & ~magnitude_mask) +
            (increment ? (64'd1 << shift_count) : 64'd0);
    end
    if (op_i == RoundCheck32) begin
        magnitude_mask = numeric_double ? 64'h41e0000000000000 : 64'h000000004f000000;
        direct_error = sign_value ? packed_value > magnitude_mask : packed_value >= magnitude_mask;
    end
    direct_result = packed_value | (sign_value ? (numeric_double ?
        64'h8000000000000000 : 64'h0000000080000000) : 64'd0);
end else if (op_i == IntLoad || op_i == Convert || op_i == Integral || op_i == RoundCheck32) begin
    target_double = (op_i == IntLoad || op_i == Convert) ? target_double_i : source_double_i;
    if (op_i == IntLoad) begin
        sign_value = !unsigned_i && a_i[31];
        significand = {32'd0, a_i[31:0]};
        if (sign_value) significand = {32'd0, (~a_i[31:0]) + 32'd1};
        exponent2 = 0;
    end else if ((op_i == Integral || op_i == RoundCheck32) && exponent2 < 0) begin
        shift_count = -exponent2;
