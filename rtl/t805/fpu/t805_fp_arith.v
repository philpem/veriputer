// Finite IEEE arithmetic for T805. ACWG appendix G supplies the abstract
// unpack/arithmetic/round/pack contract. The caller handles nonfinite values
// and division by zero. All operands and controls are captured on start.
// Serial multiplication/division avoid a combinational FP datapath. Reset
// cancels work; it does not initialise the architectural FPU register stack.
module t805_fp_arith (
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
                     Remainder = 9, RemainderFinish = 10, QuotientStart = 11;
    // NOROUND values retain the full binary64 significand behind an SN
    // tag. Source decoding is independent of the target rounding format.
    wire source_double_a = double_i || a_extended_i;
    wire source_double_b = double_i || b_extended_i;
    reg [3:0] state_q;
    reg [2:0] op_q;
    reg double_q;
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
    reg [127:0] work_q, product_q, multiplicand_q;
    reg [52:0] multiplier_q;
    reg [108:0] dividend_q, quotient_q;
    reg [52:0] remainder_q;
    reg [6:0] count_q;
    reg [111:0] root_input_q;
    reg [55:0] root_q;
    reg [113:0] root_remainder_q;
    reg [53:0] rem_value_q, rem_divisor_q;
    reg [63:0] rem_quotient_q;
    reg [11:0] rem_count_q;
    reg rem_adjust_q, rem_quotient_valid_q;
    reg rem_quotient_pending_q, rem_division_q;
    reg [63:0] rem_result_q;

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
    reg [108:0] next_quotient;
    reg increment;
    reg signed [14:0] leading_exp, minimum_exp, maximum_exp;
    reg [10:0] exponent_field;
    reg [63:0] packed_result;
    wire [63:0] integral_result = integral_nearest(packed_result, double_q);
    integer round_shift;
    reg [113:0] root_trial_remainder, root_trial_divisor;
    reg [55:0] next_root;
    reg [53:0] rem_trial;
    reg [63:0] rem_trial_quotient, rem_nearest_quotient;
    reg rem_negative;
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
        trial_remainder = {remainder_q, dividend_q[108]};
        next_quotient = quotient_q << 1;
        if (trial_remainder >= {1'b0, sig_a_q}) begin
            trial_remainder = trial_remainder - {1'b0, sig_a_q};
            next_quotient[0] = 1'b1;
        end
        root_trial_remainder = (root_remainder_q << 2) | {112'd0, root_input_q[111:110]};
        root_trial_divisor = {56'd0, root_q, 2'b01};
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
                        sig_a_q <= sig_a_q << 1;
                        exp_a_q <= exp_a_q - 1'b1;
                    end else state_q <= NormalizeB;
                end
                NormalizeB: begin
                    if ((|sig_b_q) && !sig_b_q[52]) begin
                        sig_b_q <= sig_b_q << 1;
                        exp_b_q <= exp_b_q - 1'b1;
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
                            product_q <= 0;
                            multiplicand_q <= {75'd0, sig_b_q};
                            multiplier_q <= sig_a_q;
                            count_q <= 53;
                            exp_q <= exp_a_q + exp_b_q - 15'sd104;
                            state_q <= Multiply;
                        end
                        3: begin
                            // Restoring integer division of B * 2**55 by A.
                            // The final nonzero remainder is jammed into bit
                            // zero so pack retains the exact rounding side.
                            dividend_q <= {1'd0, sig_b_q, 55'd0};
                            quotient_q <= 0;
                            remainder_q <= 0;
                            count_q <= 109;
                            exp_q <= exp_b_q - exp_a_q - 15'sd55;
                            state_q <= Divide;
                        end
                        5: begin
                            // Integer square root of sig * 2**(58 + e%2).
                            // Taking floor(e/2) is an arithmetic shift, also
                            // for negative odd exponents of subnormals.
                            root_input_q <= exp_a_q[0] ? {sig_a_q, 59'd0} :
                                                                   {1'b0, sig_a_q, 58'd0};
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
                    if (multiplier_q[0]) product_q <= product_q + multiplicand_q;
                    multiplicand_q <= multiplicand_q << 1;
                    multiplier_q <= multiplier_q >> 1;
                    count_q <= count_q - 1'b1;
                    if (count_q == 1) begin
                        work_q <= product_q + (multiplier_q[0] ? multiplicand_q : 128'd0);
                        state_q <= Pack;
                    end
                end
                Divide: begin
                    remainder_q <= trial_remainder[52:0];
                    dividend_q <= dividend_q << 1;
                    quotient_q <= next_quotient;
                    count_q <= count_q - 1'b1;
                    if (count_q == 1) begin
                        work_q <= {19'd0, next_quotient} | {127'd0, |trial_remainder};
                        state_q <= Pack;
                    end
                end
                SquareRoot: begin
                    root_input_q <= root_input_q << 2;
                    root_remainder_q <= root_trial_remainder;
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
                QuotientStart: begin
                    dividend_q <= {1'd0, sig_b_q, 55'd0};
                    quotient_q <= 0;
                    remainder_q <= 0;
                    count_q <= 109;
                    exp_q <= exp_b_q - exp_a_q - 15'sd55;
                    sign_q <= sign_a_q ^ sign_b_q;
                    round_q <= 0;
                    state_q <= Divide;
                end
                Pack: begin
                    if (!(|work_q)) begin
                        result_o <= double_q ? {sign_q, 63'd0} : {32'd0, sign_q, 31'd0};
                        if (rem_quotient_pending_q) begin
                            rem_result_q <= double_q ? {sign_q, 63'd0} : {32'd0, sign_q, 31'd0};
                            rem_quotient_pending_q <= 1'b0;
                            rem_division_q <= 1'b1;
                            state_q <= QuotientStart;
                        end else begin
                            if (rem_division_q) begin
                                quotient_o <= double_q ? {sign_q, 63'd0} : {32'd0, sign_q, 31'd0};
                                result_o <= rem_result_q;
                            end
                            busy_o <= 1'b0;
                            done_o <= 1'b1;
                            state_q <= Idle;
                        end
                    end else if (|work_q[127:56]) begin
                        work_q <= shift_jam(work_q, 1);
                        exp_q <= exp_q + 1'b1;
                    end else if (!work_q[55]) begin
                        work_q <= work_q << 1;
                        exp_q <= exp_q - 1'b1;
                    end else if (exp_q < minimum_exp - 15'sd55) begin
                        work_q <= shift_jam(work_q, minimum_exp - 15'sd55 - exp_q);
                        exp_q <= minimum_exp - 15'sd55;
                        state_q <= Round;
                    end else state_q <= Round;
                end
                Round: begin
                    if (rem_quotient_pending_q) begin
                        rem_result_q <= packed_result;
                        rem_quotient_pending_q <= 1'b0;
                        rem_division_q <= 1'b1;
                        state_q <= QuotientStart;
                    end else begin
                        result_o <= rem_division_q ? rem_result_q : packed_result;
                        if (rem_division_q) quotient_o <= integral_result;
                        overflow_o <= !rem_division_q && leading_exp > maximum_exp;
                        busy_o <= 1'b0;
                        done_o <= 1'b1;
                        state_q <= Idle;
                    end
                end
                default: state_q <= Idle;
            endcase
        end
    end
endmodule
