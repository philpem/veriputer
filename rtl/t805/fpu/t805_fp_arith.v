// Finite IEEE arithmetic for T805. ACWG appendix G supplies the abstract
// unpack/arithmetic/round/pack contract. The caller handles nonfinite values
// and division by zero. All operands and controls are captured on start.
// Registered multiplier tiles and iterative division bound arithmetic paths. Reset
// cancels work; it does not initialise the architectural FPU register stack.
module t805_fp_arith #(
    // 1: portable inferred DSP tiles; 0: explicit LUT-only tiles.
    parameter integer FPU_USE_DSP = 1
) (
    input wire clk_i,
    input wire rst_i,
    input wire start_i,
    input wire [2:0] op_i,
    input wire [63:0] a_i,
    input wire [63:0] b_i,
    input wire double_i,
    input wire a_extended_i,
    input wire b_extended_i,
    input wire [1:0] round_i,
    input wire signed [12:0] scale_i,
    output reg busy_o,
    output reg done_o,
    output reg [63:0] result_o,
    output reg [63:0] quotient_o,
    output reg overflow_o
);
    localparam [3:0] Idle = 0, NormalizeA = 1, NormalizeB = 2,
                     Dispatch = 3, Multiply = 4, Divide = 5,
                     Pack = 6, Round = 7, SquareRoot = 8,
                     Remainder = 9, RemainderFinish = 10, QuotientIntegral = 11,
                     MultiplyAccumulate = 12, MultiplyFinish = 13, QuotientZero = 14;
    // NOROUND values retain the full binary64 significand behind an SN
    // tag. Source decoding is independent of the target rounding format.
    wire source_double_a = double_i || a_extended_i;
    wire source_double_b = double_i || b_extended_i;
    reg [3:0] state_q;
    reg [2:0] op_q;
    reg double_q;
    reg multiply_single_q;
    reg [1:0] round_q;
    reg signed [14:0] scale_q;
    reg sign_a_q, sign_b_q, sign_q;
    // Decoded operands use a common 53-bit significand, with binary32
    // padded at the low end: value = significand * 2**(exponent - 52).
    // Working arithmetic instead represents work_q * 2**exp_q. Pack
    // normalises its leading bit to bit 55, leaving three rounding bits
    // for binary64 and 32 rounding bits for binary32.
    reg [52:0] sig_a_q, sig_b_q;
    reg signed [14:0] exp_a_q, exp_b_q, exp_q;
    reg [127:0] work_q;
    reg [63:0] tile_a_q, tile_b_q;
    reg [79:0] tile_sum0_q, tile_sum1_q, tile_sum2_q, tile_sum3_q;
    wire [31:0] tile_product0, tile_product1, tile_product2, tile_product3;
    t805_fp_multiply_tile #(.USE_DSP(FPU_USE_DSP)) tile0
        (clk_i, tile_a_q[63:48], tile_b_q[15:0], tile_product0);
    t805_fp_multiply_tile #(.USE_DSP(FPU_USE_DSP)) tile1
        (clk_i, tile_a_q[63:48], tile_b_q[31:16], tile_product1);
    t805_fp_multiply_tile #(.USE_DSP(FPU_USE_DSP)) tile2
        (clk_i, tile_a_q[63:48], tile_b_q[47:32], tile_product2);
    t805_fp_multiply_tile #(.USE_DSP(FPU_USE_DSP)) tile3
        (clk_i, tile_a_q[63:48], tile_b_q[63:48], tile_product3);
    // Division consumes one low significand bit followed by zeros. The
    // quotient contains at most the 56 generated binary64 result bits.
    reg dividend_bit_q;
    reg [55:0] quotient_q;
    reg [52:0] remainder_q;
    reg [6:0] count_q;
    // Square root consumes a 54-bit radicand prefix, then 29 zero pairs.
    // Keeping only that prefix avoids storing its 58-bit zero tail.
    reg [53:0] root_input_q;
    reg [55:0] root_q;
    // After each digit, the square-root remainder is at most twice the
    // partial root: processed_prefix - root**2 < 2*root + 1. A 56-bit root
    // therefore bounds the 57-bit stored remainder below 2**57. The next
    // two-bit trial remains 59 bits because this combinational view is also
    // evaluated while the final 56-bit root is held outside SquareRoot.
    // An unknown operand can prevent subtraction in simulation, so a
    // simulated remainder may exceed the bound for binary operands. Retain
    // the original width there to preserve the resulting sticky bit.
    localparam integer ROOT_REMAINDER_WIDTH = 57
        // synthesis translate_off
`ifndef SYNTHESIS
        + 57
`endif
        // synthesis translate_on
        ;
    localparam integer ROOT_TRIAL_WIDTH =
        (ROOT_REMAINDER_WIDTH < 59) ? 59 : ROOT_REMAINDER_WIDTH;
    reg [ROOT_REMAINDER_WIDTH-1:0] root_remainder_q;
    reg [53:0] rem_value_q, rem_divisor_q;
    // Holds integer quotient digits during Remainder. The fallback divide
    // reuses it to stage the packed quotient before rounding to an integer.
    reg [63:0] rem_quotient_q;
    reg [11:0] rem_count_q;
    reg rem_adjust_q, rem_quotient_valid_q;
    reg rem_quotient_pending_q, rem_division_q;
    reg [63:0] rem_result_q;

`ifndef SYNTHESIS
    // synthesis translate_off
    // Keep the procedural-if search for the original X/Z behaviour.
    function [6:0] leading_bit128_simulation;
        input [127:0] value;
        reg [127:0] stage;
        reg [6:0] position;
        begin
            stage = value;
            position = 0;
            if (|stage[127:64]) begin stage = stage >> 64; position = position + 64; end
            if (|stage[63:32]) begin stage = stage >> 32; position = position + 32; end
            if (|stage[31:16]) begin stage = stage >> 16; position = position + 16; end
            if (|stage[15:8]) begin stage = stage >> 8; position = position + 8; end
            if (|stage[7:4]) begin stage = stage >> 4; position = position + 4; end
            if (|stage[3:2]) begin stage = stage >> 2; position = position + 2; end
            if (stage[1]) position = position + 1'b1;
            leading_bit128_simulation = position;
        end
    endfunction
    // synthesis translate_on
`endif

    // Encode the highest set bit of a four-bit group. Zero maps to bit zero.
    function [1:0] leading_bit4;
        input [3:0] value;
        begin
            leading_bit4[1] = |value[3:2];
            leading_bit4[0] = value[3] || (!value[2] && value[1]);
        end
    endfunction

    // Find each nibble's winning bit independently. Each following level
    // chooses between four nonzero groups and passes the winning index up
    // the tree. Zero follows the lowest group at every level and returns 0.
    // Only the indices pass through the multiplexers, rather than the
    // progressively shifted significand used by the cascaded search.
    function [6:0] leading_bit128;
        input [127:0] value;
        reg [31:0] nibble_nonzero;
        reg [63:0] nibble_offsets;
        reg [7:0] group_nonzero;
        reg [31:0] group_offsets;
        reg [11:0] half_offsets;
        reg [3:0] present;
        reg [7:0] nibble_choices;
        reg [15:0] group_choices;
        reg [1:0] selected;
        integer nibble;
        integer group;
        integer half;
        begin
            for (nibble = 0; nibble < 32; nibble = nibble + 1) begin
                nibble_nonzero[nibble] = |value[4*nibble +: 4];
                nibble_offsets[2*nibble +: 2] = leading_bit4(value[4*nibble +: 4]);
            end
            for (group = 0; group < 8; group = group + 1) begin
                present = nibble_nonzero[4*group +: 4];
                selected = leading_bit4(present);
                nibble_choices = nibble_offsets[8*group +: 8];
                group_nonzero[group] = |present;
                group_offsets[4*group +: 4] = {selected, nibble_choices[2*selected +: 2]};
            end
            for (half = 0; half < 2; half = half + 1) begin
                selected = leading_bit4(group_nonzero[4*half +: 4]);
                group_choices = group_offsets[16*half +: 16];
                half_offsets[6*half +: 6] = {selected, group_choices[4*selected +: 4]};
            end
            leading_bit128 = (|group_nonzero[7:4]) ? {1'b1, half_offsets[11:6]} :
                                                    {1'b0, half_offsets[5:0]};
`ifndef SYNTHESIS
            // synthesis translate_off
            // The old search can skip an unknown-only upper subrange.
            // Parallel bit/group selection has different X/Z propagation.
            if ((^value) === 1'bx)
                leading_bit128 = leading_bit128_simulation(value);
            // synthesis translate_on
`endif
        end
    endfunction
    wire [6:0] leading_a = leading_bit128({75'd0, sig_a_q});
    wire [6:0] leading_b = leading_bit128({75'd0, sig_b_q});
    wire [6:0] leading_work = leading_bit128(work_q);
    wire [6:0] pack_right_shift = leading_work - 7'd55;

    // The architecturally useful quotient range fits exactly in either
    // format. Outside the guaranteed exponent-difference range the TVS
    // compatibility policy rounds division to nearest, then rounds to an
    // integral FP value. Remainder retains every quotient parity bit.
    function [63:0] encode_quotient;
        input sign;
        input [63:0] magnitude;
        input is_double;
        integer bit_index;
        integer top;
        reg [51:0] shifted;
        reg [10:0] exponent;
        begin
            top = 0;
            for (bit_index = 0; bit_index < 64; bit_index = bit_index + 1)
                if (magnitude[bit_index]) top = bit_index;
            shifted = magnitude[51:0] << (52 - top);
            exponent = top[10:0] + (is_double ? 11'd1023 : 11'd127);
            if (!(|magnitude)) encode_quotient = is_double ? {sign, 63'd0} :
                                                           {32'd0, sign, 31'd0};
            else encode_quotient = is_double ? {sign, exponent, shifted[51:0]} :
                                    {32'd0, sign, exponent[7:0], shifted[51:29]};
        end
    endfunction

    // Nearest-even floating integer rounding, preserving nonfinite values
    // and the sign of a rounded zero. Used only for the undefined quotient
    // compatibility path, after correctly rounded nearest FP division.
    function [63:0] integral_nearest;
        input [63:0] bits;
        input is_double;
        integer width;
        integer bias;
        integer exponent;
        integer shift;
        reg [63:0] magnitude, mask, discarded_bits, truncated, encoded_bias;
        reg sign;
        begin
            width = is_double ? 52 : 23;
            bias = is_double ? 1023 : 127;
            encoded_bias = is_double ? 64'd1023 : 64'd127;
            sign = is_double ? bits[63] : bits[31];
            magnitude = is_double ? {1'b0, bits[62:0]} : {33'd0, bits[30:0]};
            exponent = is_double ? {21'd0, bits[62:52]} : {24'd0, bits[30:23]};
            exponent = exponent - bias;
            truncated = magnitude;
            mask = 0;
            discarded_bits = 0;
            shift = 0;
            if (exponent < 0) begin
                truncated = (magnitude > ((encoded_bias - 1'b1) << width)) ?
                                                           (encoded_bias << width) : 64'd0;
            end else if (exponent < width) begin
                shift = width - exponent;
                mask = (64'd1 << shift) - 1'b1;
                discarded_bits = magnitude & mask;
                truncated = magnitude & ~mask;
                if ((discarded_bits > (64'd1 << (shift - 1))) ||
                    ((discarded_bits == (64'd1 << (shift - 1))) && truncated[shift]))
                    truncated = truncated + (64'd1 << shift);
            end
            integral_nearest = truncated | (is_double ? {sign, 63'd0} : {32'd0, sign, 31'd0});
        end
    endfunction

    // Jam every discarded nonzero bit into the low bit. Three extra bits
    // suffice for rounding aligned addition, including opposite signs.
`ifndef SYNTHESIS
    // synthesis translate_off
    // Preserve the original four-state helper for simulation inputs with X/Z.
    function [127:0] shift_jam_simulation;
        input [127:0] value;
        input signed [14:0] amount;
        begin
            if (amount <= 0) shift_jam_simulation = value;
            else if (amount >= 128) shift_jam_simulation = {127'd0, |value};
            else begin
                shift_jam_simulation = (value >> amount) | {127'd0, |(value << (128 - amount))};
            end
        end
    endfunction
    // synthesis translate_on
`endif

    function [127:0] shift_jam;
        input [127:0] value;
        input signed [14:0] amount;
        reg [127:0] shifted;
        reg sticky;
        integer stage;
        begin
            if (amount <= 0) shift_jam = value;
            else if (amount >= 128) shift_jam = {127'd0, |value};
            else begin
                // Constant-distance stages combine the shift and sticky
                // reduction. Each selected stage retains all discarded
                // information in bit zero for subsequent stages.
                shifted = value;
                sticky = 1'b0;
                for (stage = 0; stage < 7; stage = stage + 1) begin
                    if (amount[stage]) begin
                        sticky = |(shifted << (128 - (1 << stage)));
                        shifted = shifted >> (1 << stage);
                        shifted[0] = shifted[0] | sticky;
                    end
                end
                shift_jam = shifted;
            end
`ifndef SYNTHESIS
            // synthesis translate_off
            // The optimized body above applies to binary inputs. An unknown
            // input must retain the original helper's exact X/Z behaviour.
            if ((^{value, amount}) === 1'bx)
                shift_jam = shift_jam_simulation(value, amount);
            // synthesis translate_on
`endif
        end
    endfunction

    // For Pack's right normalisation, compute sticky in parallel with the
    // leading-bit search. A set bit was discarded exactly when its lowest
    // position is below the shift amount. For zero input the encoder returns
    // zero and its complemented index is 127, so the strict comparison keeps
    // sticky clear for every 7-bit shift.
    function [127:0] pack_shift_jam;
        input [127:0] value;
        input [6:0] amount;
        reg [127:0] reversed;
        reg [6:0] lowest_one;
        integer bit_index;
        begin
            for (bit_index = 0; bit_index < 128; bit_index = bit_index + 1)
                reversed[bit_index] = value[127-bit_index];
            lowest_one = ~leading_bit128(reversed);
            pack_shift_jam = value >> amount;
            pack_shift_jam[0] = pack_shift_jam[0] | (lowest_one < amount);
`ifndef SYNTHESIS
            // synthesis translate_off
            if ((^{value, amount}) === 1'bx)
                pack_shift_jam = shift_jam_simulation(value, $signed({8'd0, amount}));
            // synthesis translate_on
`endif
        end
    endfunction

    // Select one same-edge magnitude operation before the arithmetic result.
    // Keep procedural guard order identical to Dispatch, including X/Z
    // fall-through. Captured sign_a_q already includes subtraction's sign flip.
    reg [127:0] dispatch_left, dispatch_right;
    reg dispatch_subtract;
    wire [127:0] dispatch_result = dispatch_left +
        (dispatch_right ^ {128{dispatch_subtract}}) + {127'd0, dispatch_subtract};
`ifndef SYNTHESIS
    // synthesis translate_off
    // Keep the original wide comparison for any X/Z simulation argument.
    function round_increment_simulation;
        input [127:0] value;
        input is_double;
        input [1:0] mode;
        input negative;
        integer shift;
        reg [127:0] mask, discarded_bits, significand;
        begin
            shift = is_double ? 3 : 32;
            mask = (128'd1 << shift) - 1'b1;
            discarded_bits = value & mask;
            significand = value >> shift;
            round_increment_simulation = 1'b0;
            case (mode)
                2'd0: round_increment_simulation =
                    (discarded_bits > (128'd1 << (shift - 1))) ||
                    ((discarded_bits == (128'd1 << (shift - 1))) && significand[0]);
                2'd2: round_increment_simulation = (|discarded_bits) && !negative;
                2'd3: round_increment_simulation = (|discarded_bits) && negative;
                default: begin end
            endcase
        end
    endfunction
    // synthesis translate_on
`endif

    // Only the guard bit, lower sticky bits and retained LSB decide rounding.
    // Keep the precision-dependent right shift and all Pack/Round sequencing.
    function round_increment;
        input [127:0] value;
        input is_double;
        input [1:0] mode;
        input negative;
        reg guard_bit, sticky_bit, retained_odd, inexact;
        begin
            guard_bit = is_double ? value[2] : value[31];
            sticky_bit = is_double ? (|value[1:0]) : (|value[30:0]);
            retained_odd = is_double ? value[3] : value[32];
            inexact = guard_bit || sticky_bit;
            round_increment = 1'b0;
            case (mode)
                2'd0: round_increment = guard_bit && (sticky_bit || retained_odd);
                2'd2: round_increment = inexact && !negative;
                2'd3: round_increment = inexact && negative;
                default: begin end
            endcase
`ifndef SYNTHESIS
            // synthesis translate_off
            if ((^{value, is_double, mode, negative}) === 1'bx)
                round_increment = round_increment_simulation(value, is_double, mode, negative);
            // synthesis translate_on
`endif
        end
    endfunction

    reg [127:0] aligned_a, aligned_b, rounded_sig;
    reg [53:0] trial_remainder;
    reg [54:0] division_difference;
    reg [55:0] next_quotient;
    reg increment;
    reg signed [14:0] leading_exp, minimum_exp, maximum_exp;
    reg [10:0] exponent_field;
    reg [63:0] packed_result;
    wire [63:0] integral_result = integral_nearest(rem_quotient_q, double_q);
    wire work_zero = !(|work_q);
    wire [63:0] signed_zero = double_q ? {sign_q, 63'd0} : {32'd0, sign_q, 31'd0};
    wire start_quotient_divide = rem_quotient_pending_q &&
        ((state_q == Pack && work_zero) || state_q == Round);
    integer round_shift;
    reg [ROOT_TRIAL_WIDTH-1:0] root_trial_remainder, root_trial_divisor;
    reg [55:0] next_root;
    reg [53:0] rem_trial;
    reg [63:0] rem_trial_quotient, rem_nearest_quotient;
    reg rem_negative;
    reg next_dividend_bit;
    reg [52:0] division_remainder;
    reg [2:0] division_steps;
    integer division_step;
    always @* begin
        aligned_a = {72'd0, sig_a_q, 3'd0};
        aligned_b = {72'd0, sig_b_q, 3'd0};
        if (exp_a_q < exp_b_q)
            aligned_a = shift_jam(aligned_a, exp_b_q - exp_a_q);
        else
            aligned_b = shift_jam(aligned_b, exp_a_q - exp_b_q);
        if (sign_a_q == sign_b_q) begin
            dispatch_left = aligned_a;
            dispatch_right = aligned_b;
            dispatch_subtract = 1'b0;
        end else if (aligned_a > aligned_b) begin
            dispatch_left = aligned_a;
            dispatch_right = aligned_b;
            dispatch_subtract = 1'b1;
        end else begin
            dispatch_left = aligned_b;
            dispatch_right = aligned_a;
            dispatch_subtract = 1'b1;
        end
        // The normalized B prefix is strictly less than normalized A.
        // Dispatch preloads it as the remainder, skipping 53 leading zero
        // quotient bits. Generate four DB or three SN quotient bits/edge.
        next_dividend_bit = dividend_bit_q;
        next_quotient = quotient_q;
        division_remainder = remainder_q;
        trial_remainder = {1'b0, remainder_q};
        division_difference = 55'd0;
        division_steps = (multiply_single_q && !rem_division_q) ? 3'd3 : 3'd4;
        if (count_q < {4'd0, division_steps}) division_steps = count_q[2:0];
        for (division_step = 0; division_step < 4; division_step = division_step + 1) begin
            if (division_step < division_steps) begin
                trial_remainder = {division_remainder, next_dividend_bit};
                next_dividend_bit = 1'b0;
                next_quotient = next_quotient << 1;
                // The extra bit is the unsigned borrow. Reuse the lower
                // bits as the reduced remainder when this digit is one.
                division_difference = {1'b0, trial_remainder} - {2'b00, sig_a_q};
                if (!division_difference[54]) begin
                    trial_remainder = division_difference[53:0];
                    next_quotient[0] = 1'b1;
                end
                division_remainder = trial_remainder[52:0];
            end
        end
        root_trial_remainder =
            ({{(ROOT_TRIAL_WIDTH-ROOT_REMAINDER_WIDTH){1'b0}}, root_remainder_q} << 2) |
            {{(ROOT_TRIAL_WIDTH-2){1'b0}}, root_input_q[53:52]};
        root_trial_divisor = {{(ROOT_TRIAL_WIDTH-58){1'b0}}, root_q, 2'b01};
        next_root = root_q << 1;
        if (root_trial_remainder >= root_trial_divisor) begin
            root_trial_remainder = root_trial_remainder - root_trial_divisor;
            next_root[0] = 1'b1;
        end
        rem_trial = rem_value_q;
        rem_trial_quotient = rem_quotient_q << 1;
        if (rem_trial >= rem_divisor_q) begin
            rem_trial = rem_trial - rem_divisor_q;
            rem_trial_quotient[0] = 1'b1;
        end
        rem_negative = rem_adjust_q &&
            (({rem_value_q, 1'b0} > {1'b0, rem_divisor_q}) ||
             (({rem_value_q, 1'b0} == {1'b0, rem_divisor_q}) && rem_quotient_q[0]));
        rem_nearest_quotient = rem_quotient_q + {63'd0, rem_negative};
        minimum_exp = double_q ? -15'sd1022 : -15'sd126;
        maximum_exp = double_q ? 15'sd1023 : 15'sd127;
        round_shift = double_q ? 3 : 32;
        rounded_sig = work_q >> round_shift;
        increment = round_increment(work_q, double_q, round_q, sign_q);
        rounded_sig = rounded_sig + {127'd0, increment};
        leading_exp = exp_q + 15'sd55;
        if (double_q ? rounded_sig[53] : rounded_sig[24]) begin
            rounded_sig = rounded_sig >> 1;
            leading_exp = leading_exp + 1'b1;
        end
        exponent_field = 11'd0;
        if (double_q ? rounded_sig[52] : rounded_sig[23])
            exponent_field = double_q ? leading_exp[10:0] + 11'd1023 :
                                                leading_exp[10:0] + 11'd127;
        packed_result = double_q ? {sign_q, exponent_field, rounded_sig[51:0]} :
                          {32'd0, sign_q, exponent_field[7:0], rounded_sig[22:0]};
        if (leading_exp > maximum_exp) begin
            if ((round_q == 0) || ((round_q == 2) && !sign_q) ||
                                     ((round_q == 3) && sign_q))
                packed_result = double_q ? {sign_q, 11'h7ff, 52'd0} :
                                           {32'd0, sign_q, 8'hff, 23'd0};
            else
                packed_result = double_q ? {sign_q, 11'h7fe, 52'hfffffffffffff} :
                                           {32'd0, sign_q, 8'hfe, 23'h7fffff};
        end
    end

    always @(posedge clk_i) begin
        if (rst_i) begin
            state_q <= Idle;
            busy_o <= 1'b0;
            done_o <= 1'b0;
            result_o <= 64'd0;
            overflow_o <= 1'b0;
            quotient_o <= 64'd0;
            rem_quotient_pending_q <= 1'b0;
            rem_division_q <= 1'b0;
        end else begin
            done_o <= 1'b0;
            case (state_q)
                Idle: if (start_i) begin
                    busy_o <= 1'b1;
                    overflow_o <= 1'b0;
                    quotient_o <= 64'd0;
                    rem_quotient_pending_q <= 1'b0;
                    rem_division_q <= 1'b0;
                    op_q <= op_i;
                    double_q <= double_i;
                    multiply_single_q <= !double_i && !a_extended_i && !b_extended_i;
                    // Remainder is independent of the selected rounding mode.
                    // Ordinary SN/DB remainders are exact, but NOROUND can
                    // retain extra bits behind an SN tag: quantize those
                    // to nearest, matching the scalar remainder policy.
                    round_q <= (op_i == 3'd6) ? 2'd0 : round_i;
                    scale_q <= {{2{scale_i[12]}}, scale_i};
                    sign_a_q <= (source_double_a ? a_i[63] : a_i[31]) ^ (op_i == 1);
                    sign_b_q <= source_double_b ? b_i[63] : b_i[31];
                    if (source_double_a) begin
                        sig_a_q <= {|a_i[62:52], a_i[51:0]};
                        exp_a_q <= (|a_i[62:52]) ? $signed({4'd0, a_i[62:52]}) - 15'sd1023 : -15'sd1022;
                    end else begin
                        sig_a_q <= {|a_i[30:23], a_i[22:0], 29'd0};
                        exp_a_q <= (|a_i[30:23]) ? $signed({7'd0, a_i[30:23]}) - 15'sd127 : -15'sd126;
                    end
                    if (source_double_b) begin
                        sig_b_q <= {|b_i[62:52], b_i[51:0]};
                        exp_b_q <= (|b_i[62:52]) ? $signed({4'd0, b_i[62:52]}) - 15'sd1023 : -15'sd1022;
                    end else begin
                        sig_b_q <= {|b_i[30:23], b_i[22:0], 29'd0};
                        exp_b_q <= (|b_i[30:23]) ? $signed({7'd0, b_i[30:23]}) - 15'sd127 : -15'sd126;
                    end
                    state_q <= NormalizeA;
                end
                NormalizeA: begin
                    if ((|sig_a_q) && !sig_a_q[52]) begin
                        sig_a_q <= sig_a_q << (7'd52 - leading_a);
                        exp_a_q <= exp_a_q - $signed({8'd0, 7'd52 - leading_a});
                    end else state_q <= NormalizeB;
                end
                NormalizeB: begin
                    if ((|sig_b_q) && !sig_b_q[52]) begin
                        sig_b_q <= sig_b_q << (7'd52 - leading_b);
                        exp_b_q <= exp_b_q - $signed({8'd0, 7'd52 - leading_b});
                    end else state_q <= Dispatch;
                end
                Dispatch: begin
                    state_q <= Pack;
                    sign_q <= sign_a_q ^ sign_b_q;
                    case (op_q)
                        0, 1: begin
                            exp_q <= ((exp_a_q > exp_b_q) ? exp_a_q : exp_b_q) - 15'sd55;
                            if (sign_a_q == sign_b_q) begin
                                work_q <= dispatch_result;
                                sign_q <= sign_a_q;
                            end else if (aligned_a > aligned_b) begin
                                work_q <= dispatch_result;
                                sign_q <= sign_a_q;
                            end else begin
                                work_q <= dispatch_result;
                                sign_q <= (aligned_a == aligned_b) ? (round_q == 3) : sign_b_q;
                            end
                        end
                        2: begin
                            exp_q <= exp_a_q + exp_b_q - 15'sd104;
                            state_q <= Multiply;
                            tile_a_q <= {11'd0, sig_a_q};
                            tile_b_q <= {11'd0, sig_b_q};
                            tile_sum0_q <= 0;
                            tile_sum1_q <= 0;
                            tile_sum2_q <= 0;
                            tile_sum3_q <= 0;
                            count_q <= 4;
                            if (multiply_single_q) begin
                                // Normalized SN significands carry 29 zero
                                // low bits. Remove them before tiling.
                                tile_a_q <= {8'd0, sig_a_q[52:29], 32'd0};
                                tile_b_q <= {40'd0, sig_b_q[52:29]};
                                count_q <= 2;
                                exp_q <= exp_a_q + exp_b_q - 15'sd46;
                            end
                        end
                        3: begin
                            // Restoring integer division of B * 2**55 by A.
                            // The final nonzero remainder is jammed into bit
                            // zero so pack retains the exact rounding side.
                            dividend_bit_q <= sig_b_q[0];
                            quotient_q <= 0;
                            remainder_q <= {1'b0, sig_b_q[52:1]};
                            count_q <= multiply_single_q ? 27 : 56;
                            exp_q <= exp_b_q - exp_a_q - 15'sd55;
                            if (multiply_single_q)
                                exp_q <= exp_b_q - exp_a_q - 15'sd26;
                            state_q <= Divide;
                        end
                        5: begin
                            // Integer square root of sig * 2**(58 + e%2).
                            // Taking floor(e/2) is an arithmetic shift, also
                            // for negative odd exponents of subnormals.
                            root_input_q <= exp_a_q[0] ? {sig_a_q, 1'b0} :
                                                                   {1'b0, sig_a_q};
                            root_q <= 0;
                            root_remainder_q <= 0;
                            count_q <= 56;
                            exp_q <= (exp_a_q >>> 1) - 15'sd55;
                            sign_q <= sign_a_q;
                            state_q <= SquareRoot;
                        end
                        6: begin
                            sign_q <= sign_b_q;
                            rem_value_q <= {1'b0, sig_b_q};
                            rem_quotient_q <= 0;
                            rem_adjust_q <= 1'b1;
                            rem_quotient_valid_q <= (exp_b_q - exp_a_q) <=
                                                     (double_q ? 15'sd30 : 15'sd20);
                            if (exp_b_q >= exp_a_q) begin
                                rem_divisor_q <= {1'b0, sig_a_q};
                                rem_count_q <= exp_b_q[11:0] - exp_a_q[11:0] + 1'b1;
                                exp_q <= exp_a_q - 15'sd52;
                                state_q <= Remainder;
                            end else begin
                                rem_divisor_q <= {sig_a_q, 1'b0};
                                rem_adjust_q <= exp_b_q == exp_a_q - 1'b1;
                                exp_q <= exp_b_q - 15'sd52;
                                state_q <= RemainderFinish;
                            end
                        end
                        default: begin
                            sign_q <= sign_a_q;
                            work_q <= {72'd0, sig_a_q, 3'd0};
                            exp_q <= exp_a_q - 15'sd55 + scale_q;
                        end
                    endcase
                end
                Multiply: begin
                    // Tile products register on this edge; consume them
                    // on the next, independently of changing input ports.
                    state_q <= MultiplyAccumulate;
                end
                MultiplyAccumulate: begin
                    // Most-significant row first: Horner accumulation uses
                    // fixed shifts rather than four variable barrel shifters.
                    tile_sum0_q <= {tile_sum0_q[63:0], 16'd0} + {48'd0, tile_product0};
                    tile_sum1_q <= {tile_sum1_q[63:0], 16'd0} + {48'd0, tile_product1};
                    tile_sum2_q <= {tile_sum2_q[63:0], 16'd0} + {48'd0, tile_product2};
                    tile_sum3_q <= {tile_sum3_q[63:0], 16'd0} + {48'd0, tile_product3};
                    tile_a_q <= tile_a_q << 16;
                    count_q <= count_q - 1'b1;
                    state_q <= (count_q == 1) ? MultiplyFinish : Multiply;
                end
                MultiplyFinish: begin
                    work_q <= ({48'd0, tile_sum0_q} + {32'd0, tile_sum1_q, 16'd0}) +
                              ({16'd0, tile_sum2_q, 32'd0} + {tile_sum3_q, 48'd0});
                    state_q <= Pack;
                end
                Divide: begin
                    remainder_q <= trial_remainder[52:0];
                    dividend_bit_q <= next_dividend_bit;
                    quotient_q <= next_quotient;
                    count_q <= count_q - {4'd0, division_steps};
                    if (count_q <= {4'd0, division_steps}) begin
                        work_q <= {72'd0, next_quotient} | {127'd0, |trial_remainder};
                        state_q <= Pack;
                    end
                end
                SquareRoot: begin
                    root_input_q <= root_input_q << 2;
                    root_remainder_q <= root_trial_remainder[ROOT_REMAINDER_WIDTH-1:0];
                    root_q <= next_root;
                    count_q <= count_q - 1'b1;
                    if (count_q == 1) begin
                        work_q <= {72'd0, next_root} | {127'd0, |root_trial_remainder};
                        state_q <= Pack;
                    end
                end
                Remainder: begin
                    rem_quotient_q <= rem_trial_quotient;
                    rem_count_q <= rem_count_q - 1'b1;
                    if (rem_count_q == 1) begin
                        rem_value_q <= rem_trial;
                        state_q <= RemainderFinish;
                    end else rem_value_q <= rem_trial << 1;
                end
                RemainderFinish: begin
                    work_q <= rem_negative ? {74'd0, rem_divisor_q - rem_value_q} :
                                                                 {74'd0, rem_value_q};
                    sign_q <= sign_b_q ^ rem_negative;
                    quotient_o <= rem_quotient_valid_q ?
                        encode_quotient(sign_a_q ^ sign_b_q, rem_nearest_quotient, double_q) : 64'd0;
                    rem_quotient_pending_q <= !rem_quotient_valid_q;
                    state_q <= Pack;
                end
                Pack: begin
                    if (work_zero) begin
                        if (rem_quotient_pending_q) begin
                            result_o <= signed_zero;
                            rem_result_q <= signed_zero;
                            state_q <= Divide;
                        end else if (rem_division_q) begin
                            // Zero exits Pack directly. Give it the same
                            // completion edge as a quotient that reaches Round.
                            state_q <= QuotientZero;
                        end else begin
                            result_o <= signed_zero;
                            busy_o <= 1'b0;
                            done_o <= 1'b1;
                            state_q <= Idle;
                        end
                    end else if (|work_q[127:56]) begin
                        work_q <= pack_shift_jam(work_q, pack_right_shift);
                        exp_q <= exp_q + $signed({8'd0, pack_right_shift});
                    end else if (!work_q[55]) begin
                        work_q <= work_q << (7'd55 - leading_work);
                        exp_q <= exp_q - $signed({8'd0, 7'd55 - leading_work});
                    end else if (exp_q < minimum_exp - 15'sd55) begin
                        work_q <= shift_jam(work_q, minimum_exp - 15'sd55 - exp_q);
                        exp_q <= minimum_exp - 15'sd55;
                        state_q <= Round;
                    end else state_q <= Round;
                end
                Round: begin
                    if (rem_quotient_pending_q) begin
                        rem_result_q <= packed_result;
                        state_q <= Divide;
                    end else if (rem_division_q) begin
                        rem_quotient_q <= packed_result;
                        state_q <= QuotientIntegral;
                    end else begin
                        result_o <= packed_result;
                        overflow_o <= leading_exp > maximum_exp;
                        busy_o <= 1'b0;
                        done_o <= 1'b1;
                        state_q <= Idle;
                    end
                end
                QuotientIntegral, QuotientZero: begin
                    result_o <= rem_result_q;
                    // Keep the zero path's original sign/precision merge.
                    // It needs no integral rounding, even in four-state simulation.
                    quotient_o <= (state_q == QuotientZero) ? signed_zero : integral_result;
                    overflow_o <= 1'b0;
                    busy_o <= 1'b0;
                    done_o <= 1'b1;
                    state_q <= Idle;
                end
                default: state_q <= Idle;
            endcase
            // Seed the fallback divide on the edge that saves the remainder.
            // Its completion edge above pays back the saved setup clock,
            // keeping busy, done and the published results on their old edges.
            if (start_quotient_divide) begin
                dividend_bit_q <= sig_b_q[0];
                quotient_q <= 0;
                remainder_q <= {1'b0, sig_b_q[52:1]};
                count_q <= 56;
                exp_q <= exp_b_q - exp_a_q - 15'sd55;
                sign_q <= sign_a_q ^ sign_b_q;
                round_q <= 0;
                rem_quotient_pending_q <= 1'b0;
                rem_division_q <= 1'b1;
            end
        end
    end
endmodule

// Unsigned registered 16x16 tiles fit native multipliers on both target
// families. The logic branch uses explicit partial products, so its resource
// policy does not depend on a vendor honouring a DSP-disable attribute.
/* verilator lint_off DECLFILENAME */
module t805_fp_multiply_tile #(
    parameter integer USE_DSP = 1
) (
    input wire clk_i,
    input wire [15:0] a_i,
    input wire [15:0] b_i,
    output reg [31:0] product_o
);
    generate
        if (USE_DSP != 0) begin : g_dsp
            (* use_dsp = "yes", use_dsp48 = "yes", multstyle = "dsp" *)
            wire [31:0] product = a_i * b_i;
            always @(posedge clk_i) product_o <= product;
        end else begin : g_logic
            wire [31:0] level0 [0:15];
            wire [31:0] level1 [0:7];
            wire [31:0] level2 [0:3];
            wire [31:0] level3 [0:1];
            genvar bit_index;
            for (bit_index = 0; bit_index < 16; bit_index = bit_index + 1) begin : g_partial
                assign level0[bit_index] = ({16'd0, a_i} & {32{b_i[bit_index]}}) << bit_index;
            end
            for (bit_index = 0; bit_index < 8; bit_index = bit_index + 1) begin : g_add1
                assign level1[bit_index] = level0[2*bit_index] + level0[2*bit_index+1];
            end
            for (bit_index = 0; bit_index < 4; bit_index = bit_index + 1) begin : g_add2
                assign level2[bit_index] = level1[2*bit_index] + level1[2*bit_index+1];
            end
            for (bit_index = 0; bit_index < 2; bit_index = bit_index + 1) begin : g_add3
                assign level3[bit_index] = level2[2*bit_index] + level2[2*bit_index+1];
            end
            always @(posedge clk_i) product_o <= level3[0] + level3[1];
        end
    endgenerate
endmodule
/* verilator lint_on DECLFILENAME */
