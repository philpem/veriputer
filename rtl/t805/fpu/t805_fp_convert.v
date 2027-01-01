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
    output wire [63:0] result_o,
    output wire error_o
);
    wire unused_ready;
    t805_fp_convert_datapath #(.PIPELINED(0)) datapath (
        .clk_i(1'b0), .rst_i(1'b0), .start_i(1'b0), .ready_o(unused_ready),
        .op_i(op_i), .a_i(a_i), .integer_data_i(a_i[31:0]),
        .source_double_i(source_double_i),
        .extended_i(extended_i), .extended_data_i(extended_data_i),
        .target_double_i(target_double_i), .unsigned_i(unsigned_i), .round_i(round_i),
        .result_o(result_o), .error_o(error_o));
endmodule

// The processor uses the registered prepare/pack boundary. The combinational
// wrapper above remains the numerical specification interface for helpers and
// standalone qualification. PIPELINED is an internal elaboration choice, not a
// processor configuration option. One outstanding job owns all captured data.
// IntLoad takes its word from integer_data_i so the CPU's late memory read
// does not feed floating-point unpacking or the prepared bypass result.
/* verilator lint_off DECLFILENAME */
module t805_fp_convert_datapath #(
    parameter integer PIPELINED = 0
) (
    input wire clk_i,
    input wire rst_i,
    input wire start_i,
    input wire [3:0] op_i,
    input wire [63:0] a_i,
    input wire [31:0] integer_data_i,
    input wire source_double_i,
    input wire extended_i,
    input wire [63:0] extended_data_i,
    input wire target_double_i,
    input wire unsigned_i,
    input wire [1:0] round_i,
    output reg [63:0] result_o,
    output reg error_o,
    output wire ready_o
);
    localparam [3:0] IntLoad = 4'd0, Convert = 4'd1, Integral = 4'd2,
                     RoundCheck32 = 4'd3, Check32 = 4'd4, Check64 = 4'd5,
                     TruncStore = 4'd6, NoRound = 4'd7, Absolute = 4'd8;
    // Source tag controls pass-through results and integral output format.
    // NOROUND's shadow instead supplies the exact numerical significand;
    // interpreting that source as DB must not change the architectural tag.
    // IntLoad prepares its value from integer_data_i, leaving this
    // floating-point source selection independent of opcode decode.
    wire numeric_double = source_double_i || extended_i;
    wire [63:0] numeric_data = extended_i ? extended_data_i : a_i;
    reg sign_value, nonfinite, nan_value, target_double;
    reg [63:0] significand, rounded, packed_value, magnitude_mask;
    reg [63:0] fraction_mask, integer_value, packed_exponent;
    reg [10:0] exponent_field;
    reg [7:0] rebased;
    reg guard_bit, sticky_bit, inexact, increment, overflow;
    // Unpack gives exponent2 in [-1074, 972], including exponent-all-ones
    // encodings. Integral rounding can replace it with zero. With leading
    // in [0,63], leading_exponent is in [-1074,1035]. The minimum output
    // exponent clamps base_exponent to at least -1022. Adding the bias and
    // the rounding carry gives at most 2059. Keep the arithmetic signed and
    // 13 bits wide to avoid long exponent carries.
    reg signed [12:0] exponent2, source_fraction, source_bias;
    reg signed [12:0] target_fraction, target_bias, leading, leading_exponent;
    reg signed [12:0] shift_count, rounded_exponent;
    reg [63:0] direct_result;
    reg direct_error, pack_required;
    wire [63:0] pack_significand, pack_direct_result;
    wire signed [12:0] pack_exponent2;
    wire pack_sign, pack_double, pack_enable, pack_direct_error, pack_is_convert;
    wire [1:0] pack_round;
    generate
        if (PIPELINED != 0) begin : g_registered
            reg ready_r;
            reg [63:0] significand_r, direct_result_r;
            reg signed [12:0] exponent_r;
            reg sign_r, double_r, enable_r, error_r, convert_r;
            reg [1:0] round_r;
            always @(posedge clk_i) begin
                if (rst_i) ready_r <= 1'b0;
                else ready_r <= start_i;
                // Validity cancels on reset; datapath registers need no reset.
                if (start_i) begin
                    significand_r <= significand;
                    exponent_r <= exponent2;
                    sign_r <= sign_value;
                    double_r <= target_double;
                    round_r <= round_i;
                    enable_r <= pack_required;
                    direct_result_r <= direct_result;
                    error_r <= direct_error;
                    convert_r <= op_i == Convert;
                end
            end
            assign ready_o = ready_r;
            assign pack_significand = significand_r;
            assign pack_exponent2 = exponent_r;
            assign pack_sign = sign_r;
            assign pack_double = double_r;
            assign pack_round = round_r;
            assign pack_enable = enable_r;
            assign pack_direct_result = direct_result_r;
            assign pack_direct_error = error_r;
            assign pack_is_convert = convert_r;
        end else begin : g_combinational
            assign ready_o = 1'b0;
            assign pack_significand = significand;
            assign pack_exponent2 = exponent2;
            assign pack_sign = sign_value;
            assign pack_double = target_double;
            assign pack_round = round_i;
            assign pack_enable = pack_required;
            assign pack_direct_result = direct_result;
            assign pack_direct_error = direct_error;
            assign pack_is_convert = op_i == Convert;
        end
    endgenerate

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

    // Index the highest set bit in a four-bit value, with zero mapping to zero.
    function [1:0] leading_bit4;
        input [3:0] value;
        begin
            leading_bit4[1] = |value[3:2];
            leading_bit4[0] = value[3] || (value[1] && !value[2]);
        end
    endfunction

    // Encode the nibbles in parallel and select the winner within each group
    // of four. Selecting the highest nonzero group then supplies the upper
    // two result bits and its local index. An all-zero input returns zero.
    function [5:0] leading_bit;
        input [63:0] value;
        reg [3:0] group_nonzero;
        reg [15:0] group_positions;
        reg [3:0] nibble_nonzero;
        reg [7:0] nibble_positions;
        reg [3:0] nibble;
        reg [1:0] nibble_index, group_index;
        reg [5:0] position;
        integer group, slot;
`ifndef SYNTHESIS
        // synthesis translate_off
        integer bit_index;
        // synthesis translate_on
`endif
        begin
            for (group = 0; group < 4; group = group + 1) begin
                for (slot = 0; slot < 4; slot = slot + 1) begin
                    nibble = value[16*group + 4*slot +: 4];
                    nibble_nonzero[slot] = |nibble;
                    nibble_positions[2*slot +: 2] = leading_bit4(nibble);
                end
                group_nonzero[group] = |nibble_nonzero;
                nibble_index = leading_bit4(nibble_nonzero);
                group_positions[4*group +: 4] = {
                    nibble_index, nibble_positions[2*nibble_index +: 2]
                };
            end
            group_index = leading_bit4(group_nonzero);
            position = {group_index, group_positions[4*group_index +: 4]};
`ifndef SYNTHESIS
            // synthesis translate_off
            // Match the original procedural-if policy for unknown bits.
            if ((^value) === 1'bx) begin
                position = 6'd0;
                for (bit_index = 0; bit_index < 64; bit_index = bit_index + 1)
                    if (value[bit_index]) position = bit_index[5:0];
            end
            // synthesis translate_on
`endif
            leading_bit = position;
        end
    endfunction

    // IEEE magnitude fields are ordered for each encoding. The asymmetric
    // signed range includes -2**(n-1) and excludes +2**(n-1).
    function encoded_outside_integer;
        input [63:0] value;
        input is_double;
        input wide;
        reg [10:0] exponent_bits, bound_exponent;
        reg fraction_nonzero, negative;
        begin
            if (is_double) begin
                exponent_bits = value[62:52];
                bound_exponent = wide ? 11'd1086 : 11'd1054;
                fraction_nonzero = |value[51:0];
                negative = value[63];
            end else begin
                exponent_bits = {3'd0, value[30:23]};
                bound_exponent = wide ? 11'd190 : 11'd158;
                fraction_nonzero = |value[22:0];
                negative = value[31];
            end
            encoded_outside_integer = (exponent_bits > bound_exponent) ||
                ((exponent_bits == bound_exponent) && (!negative || fraction_nonzero));
        end
    endfunction

    // Exact range of the rounded signed 32-bit integer result. Compare the
    // visible IEEE operand or exact binary64 shadow to the rounding boundary;
    // error must not wait for the variable mask, rounded value and carry chain.
    // REAL32 has no representable fractional neighbours at 2**31. REAL64
    // distinguishes the half-way and one-unit boundaries (ties to even).
    function rounded_outside32;
        input [63:0] value;
        input is_double;
        input [1:0] mode;
        reg negative;
        reg [63:0] magnitude, bound;
        reg inclusive;
        begin
            negative = is_double ? value[63] : value[31];
            magnitude = is_double ? {1'b0, value[62:0]} : {33'd0, value[30:0]};
            bound = is_double ? 64'h41e0000000000000 : 64'h000000004f000000;
            inclusive = !negative;
            if (is_double) begin
                case (mode)
                    2'd0: begin
                        bound = negative ? 64'h41e0000000100000 : 64'h41dfffffffe00000;
                        inclusive = !negative;
                    end
                    2'd1: begin
                        bound = negative ? 64'h41e0000000200000 : 64'h41e0000000000000;
                        inclusive = 1'b1;
                    end
                    2'd2: begin
                        bound = negative ? 64'h41e0000000200000 : 64'h41dfffffffc00000;
                        inclusive = negative;
                    end
                    2'd3: begin
                        bound = 64'h41e0000000000000;
                        inclusive = !negative;
                    end
                endcase
            end
            rounded_outside32 = inclusive ? magnitude >= bound : magnitude > bound;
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
            direct_result = source_double_i ? {1'b0, a_i[62:0]} :
                                        {33'd0, a_i[30:0]};
            direct_error = nonfinite;
        end else if (op_i == NoRound) begin
            // This instruction is specified for REAL64. Raw exponent
            // rebiasing wraps to eight bits, including nonfinite/subnormal
            // inputs outside its useful domain (observed TVS1 policy).
            // Low eight bits of (exponent - 896): 896 modulo 256 is 128.
            rebased = a_i[59:52] - 8'd128;
            if (a_i[62:52] == 0) rebased = 8'd0;
            direct_result = {32'd0, a_i[63], rebased, a_i[51:29]};
            if (a_i[62:0] == 0) direct_result = {32'd0, a_i[63], 31'd0};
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
            direct_result = nonfinite ? 64'd0 : {32'd0, integer_value[31:0]};
        end else if (op_i == Check32 || op_i == Check64) begin
            direct_error = nonfinite ||
                encoded_outside_integer(numeric_data, numeric_double, op_i == Check64);
`ifndef SYNTHESIS
            // synthesis translate_off
            if ((^{numeric_data, numeric_double, op_i}) === 1'bx)
                direct_error = nonfinite || outside_integer(significand, exponent2,
                    sign_value, op_i == Check32 ? 31 : 63);
            // synthesis translate_on
`endif
        end else if ((op_i == Integral || op_i == RoundCheck32) && nonfinite) begin
            direct_error = 1'b1;
        end else if (op_i == Convert && nonfinite) begin
            direct_error = 1'b1;
            if (source_double_i == target_double_i) begin
                direct_result = source_double_i ? a_i : {32'd0, a_i[31:0]};
            end else if (target_double_i) begin
                direct_result = {a_i[31], 11'h7ff, a_i[22:0], 29'd0};
            end else if (nan_value) begin
                // ACWG 7.9: every REAL64 NaN becomes this positive REAL32
                // NaN; retain neither its sign nor its original payload.
                direct_result = 64'h000000007f820000;
            end else begin
                direct_result = {32'd0, a_i[63], 8'hff, 23'd0};
            end
        end else if ((op_i == Integral || op_i == RoundCheck32) && !extended_i) begin
            // Ordinary IEEE inputs can round directly in their encoding. The
            // retained exponent/fraction already is normalized; do not round
            // an integer significand and then normalize and pack it again.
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
                direct_error = rounded_outside32(numeric_data, numeric_double, round_i);
`ifndef SYNTHESIS
                // synthesis translate_off
                if ((^{numeric_data, numeric_double, round_i}) === 1'bx) begin
                    magnitude_mask = numeric_double ? 64'h41e0000000000000 :
                                                      64'h000000004f000000;
                    direct_error = sign_value ? packed_value > magnitude_mask :
                                               packed_value >= magnitude_mask;
                end
                // synthesis translate_on
`endif
            end
            direct_result = packed_value | (sign_value ? (numeric_double ?
                64'h8000000000000000 : 64'h0000000080000000) : 64'd0);
        end else if (op_i == IntLoad || op_i == Convert ||
                     op_i == Integral || op_i == RoundCheck32) begin
            target_double = (op_i == IntLoad || op_i == Convert) ?
                            target_double_i : source_double_i;
            if (op_i == IntLoad) begin
                sign_value = !unsigned_i && integer_data_i[31];
                significand = {32'd0, integer_data_i};
                if (sign_value) significand = {32'd0, (~integer_data_i) + 32'd1};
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
            if (op_i == RoundCheck32) begin
                direct_error = rounded_outside32(numeric_data, numeric_double, round_i);
`ifndef SYNTHESIS
                // synthesis translate_off
                if ((^{numeric_data, numeric_double, round_i, extended_i}) === 1'bx)
                    direct_error = outside_integer(significand, exponent2, sign_value, 31);
                // synthesis translate_on
`endif
            end

            pack_required = 1'b1;
        end
    end

    reg [63:0] pack_rounded, pack_value, pack_mask;
    reg pack_guard, pack_sticky, pack_inexact, pack_increment, pack_overflow;
    reg signed [12:0] pack_shift;
    reg signed [12:0] base_exponent, biased_exponent;
    reg pack_carry;
`ifndef SYNTHESIS
    // synthesis translate_off
    reg signed [12:0] legacy_exponent;
    reg [63:0] legacy_rounded;
    // synthesis translate_on
`endif
    always @* begin
        result_o = pack_direct_result;
        error_o = pack_direct_error;
        pack_rounded = 64'd0;
        pack_value = 64'd0;
        pack_mask = 64'd0;
        pack_guard = 1'b0;
        pack_sticky = 1'b0;
        pack_inexact = 1'b0;
        pack_increment = 1'b0;
        pack_overflow = 1'b0;
        target_fraction = pack_double ? 52 : 23;
        target_bias = pack_double ? 1023 : 127;
        leading = 0;
        leading_exponent = 0;
        pack_shift = 0;
        rounded_exponent = 0;
        base_exponent = 0;
        biased_exponent = 0;
        pack_carry = 1'b0;
`ifndef SYNTHESIS
        // synthesis translate_off
        legacy_exponent = 0;
        legacy_rounded = 64'd0;
        // synthesis translate_on
`endif
        if (pack_enable) begin

            // Pack exact sig*2**exponent2 to the destination format. Quantize
            // subnormals at their fixed minimum quantum, using guard/sticky
            // bits even when the source is far smaller than one output ulp.
            leading = $signed({7'd0, leading_bit(pack_significand)});
            leading_exponent = leading + pack_exponent2;
            // In the normal case exponent2 cancels from the shift distance.
            // Do not send the shifter control through add/max/sub/sub first.
            pack_shift = (leading_exponent > 1-target_bias) ?
                          leading - target_fraction :
                          (1-target_bias-target_fraction) - pack_exponent2;
            base_exponent = (leading_exponent > 1-target_bias) ?
                            leading_exponent : 1-target_bias;
            biased_exponent = base_exponent + target_bias;
            pack_rounded = pack_significand;
            if (pack_shift > 0) begin
                {pack_rounded, pack_guard, pack_sticky} = right_shift_parts(pack_significand, pack_shift);
            end else begin
                pack_rounded = pack_significand << (-pack_shift);
            end
            pack_inexact = pack_guard || pack_sticky;
            pack_increment = (pack_round == 2'd0 && pack_guard && (pack_sticky || pack_rounded[0])) ||
                        (pack_round == 2'd2 && !pack_sign && pack_inexact) ||
                        (pack_round == 2'd3 && pack_sign && pack_inexact);
            // Quantisation leaves at most the hidden bit and the destination
            // fraction. Only incrementing an all-ones retained significand
            // can carry into the next exponent. Determine the carry and the
            // two exponent outcomes in parallel with the fraction increment.
            pack_carry = pack_increment && (pack_double ?
                         (&pack_rounded[52:0]) : (&pack_rounded[23:0]));
            pack_rounded = pack_rounded + {63'd0, pack_increment};
`ifndef SYNTHESIS
            // synthesis translate_off
            legacy_rounded = pack_rounded;
            // synthesis translate_on
`endif
            if (pack_carry) pack_rounded = pack_rounded >> 1;
            rounded_exponent = pack_carry ? biased_exponent + 13'sd1 : biased_exponent;
            pack_overflow = pack_significand != 0 && ((base_exponent > target_bias) ||
                            (pack_carry && (base_exponent == target_bias)));
            if (pack_double) begin
                pack_value = {1'b0, pack_rounded[52] ? rounded_exponent[10:0] : 11'd0,
                              pack_rounded[51:0]};
            end else begin
                pack_value = {33'd0, pack_rounded[23] ? rounded_exponent[7:0] : 8'd0,
                              pack_rounded[22:0]};
            end
`ifndef SYNTHESIS
            // synthesis translate_off
            // The shared carry/format decisions assume known inputs. For
            // X/Z, retain the original procedural comparisons and packing.
            if ((^{pack_significand, pack_exponent2, pack_double, pack_round, pack_sign}) === 1'bx) begin
                legacy_exponent = pack_exponent2 + pack_shift + target_fraction;
                if (legacy_rounded >= (64'd1 << (target_fraction+1))) begin
                    legacy_rounded = legacy_rounded >> 1;
                    legacy_exponent = legacy_exponent + 13'sd1;
                end
                pack_overflow = pack_significand != 0 && legacy_exponent > target_bias;
                if (legacy_rounded < (64'd1 << target_fraction)) begin
                    pack_value = legacy_rounded;
                end else begin
                    legacy_exponent = legacy_exponent + target_bias;
                    pack_value = (legacy_rounded - (64'd1 << target_fraction)) |
                                 ({51'd0, legacy_exponent} << target_fraction);
                end
            end
            // synthesis translate_on
`endif
            if (pack_significand == 0) begin
                pack_value = 64'd0;
            end else if (pack_overflow) begin
                pack_mask = pack_double ? 64'h7ff0000000000000 : 64'h000000007f800000;
                if (pack_round == 2'd0 || (pack_round == 2'd2 && !pack_sign) ||
                    (pack_round == 2'd3 && pack_sign)) pack_value = pack_mask;
                else pack_value = pack_mask - 64'd1;
            end
            if (pack_double) result_o = pack_value | {pack_sign, 63'd0};
            else result_o = {32'd0, pack_value[31:0] | {pack_sign, 31'd0}};
            if (pack_is_convert) error_o = pack_overflow;
        end
    end
endmodule
/* verilator lint_on DECLFILENAME */
