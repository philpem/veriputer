// Combinational integer/format conversions (ACWG Appendix G, pp159-161).
// All values are raw IEEE encodings. A significand and a power of two are
// sufficient for these operations: no host real types or divider is used.
// error_o reports a new FP_Error cause; the owning core makes it sticky.
module t805_fp_convert (
    input wire [3:0] op_i,
    input wire [63:0] a_i,
    input wire source_double_i,
    input wire extended_i,
    input wire [63:0] extended_data_i,
    input wire target_double_i,
    input wire unsigned_i,
    input wire [1:0] round_i,
    output reg [63:0] result_o,
    output reg error_o
);
    localparam [3:0] IntLoad = 4'd0, Convert = 4'd1, Integral = 4'd2,
                     RoundCheck32 = 4'd3, Check32 = 4'd4, Check64 = 4'd5,
                     TruncStore = 4'd6, NoRound = 4'd7, Absolute = 4'd8;
    // Source tag controls pass-through results and integral output format.
    // NOROUND's shadow instead supplies the exact numerical significand;
    // interpreting that source as DB must not change the architectural tag.
    wire numeric_double = source_double_i || (extended_i && op_i != IntLoad);
    wire [63:0] numeric_data = (extended_i && op_i != IntLoad) ? extended_data_i : a_i;
    reg sign_value, nonfinite, nan_value, target_double;
    reg [63:0] significand, rounded, packed_value, magnitude_mask;
    reg [63:0] fraction_mask, integer_value, packed_exponent;
    reg [10:0] exponent_field;
    reg [7:0] rebased;
    reg guard_bit, sticky_bit, inexact, increment, overflow;
    integer exponent2, source_fraction, source_bias;
    integer target_fraction, target_bias, leading, leading_exponent;
    integer quantum, shift_count, rounded_exponent, i;

    // Compare the exact value against MinINT <= x < 2**(n-1). For integer
    // inputs this is the signed range check. ACWG requires integral check
    // operands; accepting positive fractional values above MaxINT but below
    // the exclusive bound follows T805G TVS CHKI32 DB packet 80.
`ifndef SYNTHESIS
    // synthesis translate_off
    // Preserve the original four-state helper for simulation inputs with X/Z.
    function outside_integer_simulation;
        input [63:0] sig;
        input integer exp2;
        input negative;
        input integer sign_position;
        reg [127:0] limit_value, scaled;
        begin
            limit_value = 128'd1 << sign_position;
            if (sig == 0) begin
                outside_integer_simulation = 1'b0;
            end else if (exp2 >= 0) begin
                if (exp2 > 63) outside_integer_simulation = 1'b1;
                else begin
                    scaled = {64'd0, sig} << exp2;
                    outside_integer_simulation = negative ? scaled > limit_value : scaled >= limit_value;
                end
            end else if (exp2 < -64) begin
                outside_integer_simulation = 1'b0;
            end else begin
                scaled = limit_value << (-exp2);
                outside_integer_simulation = negative ? {64'd0, sig} > scaled : {64'd0, sig} >= scaled;
            end
        end
    endfunction
    // synthesis translate_on
`endif

    function outside_integer;
        input [63:0] sig;
        input integer exp2;
        input negative;
        input integer sign_position;
        reg signed [8:0] bound_power;
        reg [63:0] limit_value;
        begin
            // Callers use sign positions 31 or 63. After the exponent
            // guards, their bound powers lie in [-32, 127]. Compare the
            // unscaled significand against the exact power-of-two limit.
            bound_power = sign_position[8:0] - exp2[8:0];
            limit_value = 64'd1 << bound_power[5:0];
            if (sig == 0) outside_integer = 1'b0;
            else if (exp2 > 63) outside_integer = 1'b1;
            else if (exp2 < -64) outside_integer = 1'b0;
            else if (bound_power < 0) outside_integer = 1'b1;
            else if (bound_power >= 64) outside_integer = 1'b0;
            else outside_integer = negative ? sig > limit_value : sig >= limit_value;
`ifndef SYNTHESIS
            // synthesis translate_off
            // The optimized body above applies to binary inputs. An unknown
            // input must retain the original helper's exact X/Z behaviour.
            if ((^{sig, exp2, negative, sign_position}) === 1'bx)
                outside_integer = outside_integer_simulation(sig, exp2, negative, sign_position);
            // synthesis translate_on
`endif
        end
    endfunction

`ifndef SYNTHESIS
    // synthesis translate_off
    function [65:0] right_shift_parts_simulation;
        input [63:0] value;
        input integer amount;
        reg [63:0] shifted;
        reg sim_guard, sim_sticky;
        integer bit_index;
        begin
            shifted = amount >= 64 ? 64'd0 : value >> amount;
            sim_guard = amount <= 64 ? value[amount-1] : 1'b0;
            sim_sticky = 1'b0;
            for (bit_index = 0; bit_index < 64; bit_index = bit_index + 1)
                if (bit_index < amount-1) sim_sticky = sim_sticky | value[bit_index];
            right_shift_parts_simulation = {shifted, sim_guard, sim_sticky};
        end
    endfunction
    // synthesis translate_on
`endif

    // Positive right shifts return full64 data, guard and sticky together.
    // The first caller negates an unpacked exponent in [-1074, 972]; the
    // second has an explicit positive-count guard. Nonpositive counts are
    // outside this hardware helper's private domain, not a new left shift.
    function [65:0] right_shift_parts;
        input [63:0] value;
        input integer amount;
        reg [65:0] shifted;
        reg sticky;
        integer stage;
        begin
            shifted = 66'd0;
            sticky = 1'b0;
            stage = 0;
            right_shift_parts = 66'd0;
            if (amount > 64) begin
                right_shift_parts = {64'd0, 1'b0, |value};
            end else if (amount == 64) begin
                right_shift_parts = {64'd0, value[63], |value[62:0]};
            end else if (amount > 0) begin
                shifted = {value, 2'b00};
                sticky = 1'b0;
                for (stage = 0; stage < 6; stage = stage + 1) begin
                    if (amount[stage]) begin
                        sticky = |(shifted << (66 - (1 << stage)));
                        shifted = shifted >> (1 << stage);
                        shifted[0] = shifted[0] | sticky;
                    end
                end
                right_shift_parts = shifted;
            end
`ifndef SYNTHESIS
            // synthesis translate_off
            // Preserve original X/Z extraction and invalid-private-call
            // behaviour without adding the legacy datapath to hardware.
            if (((^{value, amount}) === 1'bx) || (amount <= 0))
                right_shift_parts = right_shift_parts_simulation(value, amount);
            // synthesis translate_on
`endif
        end
    endfunction

    always @* begin
        source_fraction = numeric_double ? 52 : 23;
        source_bias = numeric_double ? 1023 : 127;
        sign_value = numeric_double ? numeric_data[63] : numeric_data[31];
        exponent_field = numeric_double ? numeric_data[62:52] : {3'd0, numeric_data[30:23]};
        fraction_mask = numeric_double ? 64'h000fffffffffffff : 64'h00000000007fffff;
        significand = numeric_data & fraction_mask;
        // Classification belongs to the visible encoding, not hidden bits.
        nonfinite = source_double_i ? (&a_i[62:52]) : (&a_i[30:23]);
        nan_value = nonfinite && (source_double_i ? (|a_i[51:0]) : (|a_i[22:0]));
        exponent2 = 1 - source_bias - source_fraction;
        if (exponent_field != 0) begin
            significand = significand | (64'd1 << source_fraction);
            exponent2 = {21'd0, exponent_field} - source_bias - source_fraction;
        end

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
                {rounded, guard_bit, sticky_bit} = right_shift_parts(significand, shift_count);
                inexact = guard_bit || sticky_bit;
                increment = (round_i == 2'd0 && guard_bit && (sticky_bit || rounded[0])) ||
                            (round_i == 2'd2 && !sign_value && inexact) ||
                            (round_i == 2'd3 && sign_value && inexact);
                significand = rounded + {63'd0, increment};
                exponent2 = 0;
            end
            if (op_i == RoundCheck32)
                error_o = outside_integer(significand, exponent2, sign_value, 31);

            // Pack exact sig*2**exponent2 to the destination format. Quantize
            // subnormals at their fixed minimum quantum, using guard/sticky
            // bits even when the source is far smaller than one output ulp.
            target_fraction = target_double ? 52 : 23;
            target_bias = target_double ? 1023 : 127;
            for (i = 0; i < 64; i = i + 1)
                if (significand[i]) leading = i;
            leading_exponent = leading + exponent2;
            quantum = ((leading_exponent > 1-target_bias) ? leading_exponent :
                       1-target_bias) - target_fraction;
            shift_count = quantum - exponent2;
            rounded = significand;
            guard_bit = 1'b0;
            sticky_bit = 1'b0;
            if (shift_count > 0) begin
                {rounded, guard_bit, sticky_bit} = right_shift_parts(significand, shift_count);
            end else begin
                rounded = significand << (-shift_count);
            end
            inexact = guard_bit || sticky_bit;
            increment = (round_i == 2'd0 && guard_bit && (sticky_bit || rounded[0])) ||
                        (round_i == 2'd2 && !sign_value && inexact) ||
                        (round_i == 2'd3 && sign_value && inexact);
            rounded = rounded + {63'd0, increment};
            if (rounded >= (64'd1 << (target_fraction+1))) begin
                rounded = rounded >> 1;
                quantum = quantum + 1;
            end
            rounded_exponent = quantum + target_fraction;
            overflow = significand != 0 && rounded_exponent > target_bias;
            if (significand == 0) begin
                packed_value = 64'd0;
            end else if (overflow) begin
                magnitude_mask = target_double ? 64'h7ff0000000000000 : 64'h000000007f800000;
                if (round_i == 2'd0 || (round_i == 2'd2 && !sign_value) ||
                    (round_i == 2'd3 && sign_value)) packed_value = magnitude_mask;
                else packed_value = magnitude_mask - 64'd1;
            end else if (rounded < (64'd1 << target_fraction)) begin
                packed_value = rounded;
            end else begin
                packed_value = rounded - (64'd1 << target_fraction);
                rounded_exponent = rounded_exponent + target_bias;
                packed_exponent = {32'd0, rounded_exponent[31:0]} << target_fraction;
                packed_value = packed_value | packed_exponent;
            end
            if (target_double) result_o = packed_value | {sign_value, 63'd0};
            else result_o = {32'd0, packed_value[31:0] | {sign_value, 31'd0}};
            if (op_i == Convert) error_o = overflow;
        end
    end
endmodule
