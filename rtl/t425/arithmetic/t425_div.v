// t425_div - iterative NON-RESTORING divider: unsigned 64-bit dividend by
// 32-bit divisor, 32, 16 or 8 iteration clocks per operation (no combinational divider: those
// hang synthesis tools and wreck the EP2C5 resource budget).
//
// Algorithm (Gavin Crate's recovered-T425 microcode recurrence, docs/architecture.md
// Phase 2): keep a signed working remainder R and, for each of the 32
// dividend bits (most-significant low-word bit first), shift R left one
// place bringing in the next dividend bit, then add or subtract the divisor
// according to R's *previous* sign, and emit the quotient bit from the new
// sign:
//
//   R' = (R << 1) | dividend_bit;
//   R  = R' - D  if R >= 0 else R' + D;
//   q  = ~R[sign];
//
// A final correction adds D back when R ended negative, leaving the
// non-negative remainder. The 32-bit div/rem case starts R at 0 (the
// dividend's high word is zero); the 64-bit ldiv case starts R at the high
// word, which is why the same 32 steps cover both. Restoring and
// non-restoring division produce identical quotient and remainder for every
// non-zero divisor, so this is a drop-in replacement for the former 64-step
// restoring unit (verified against it for all valid inputs; see docs/architecture.md).
//
// Signed division (div/rem) is handled by the core: it divides magnitudes
// and applies the sign to the results, matching the T414 microcode:
//   div: error if divisor=0 or (dividend=MinInt and divisor=-1); A := B/A
//        (truncating), B := C
//   rem: error only if divisor=0 (ACWG p135 erratum); A := B rem A
//        (sign of dividend), B := C
//   ldiv: unsigned (C:B) / A; error if C >= A; A := quotient, B := remainder
//
// One start pulse begins 32 radix-2 steps (one, two or four per clock); `done` pulses for one
// cycle with `quot`/`rem` valid. New starts restart the operation, including while busy. The
// quotient is returned with a zero high word (it always fits 32 bits for the
// div/rem and valid-ldiv cases the core commits); on the error cases
// (divisor=0, ldiv C>=A) the outputs are discarded by the core and the high
// word is not architecturally meaningful.

`default_nettype none

// Style note: this project follows the LowRISC Verilog style guide's
// Verilog-2001-compatible subset (no `logic`/`always_ff` - see
// docs/maintenance.md). Reset is synchronous active-high (rst_i), a
// documented deviation from the guide's active-low default: it keeps
// register initialisation BRAM-friendly on the target FPGAs.
module t425_div #(parameter integer DIV_ALGORITHM = DIVIDER_NONRESTORING) (
    input  wire        clk_i,
    input  wire        rst_i,        // synchronous, active-high
    input  wire        start_i,
    input  wire [63:0] dividend_i,
    input  wire [31:0] divisor_i,
    output reg  [63:0] quot_o,
    output reg  [31:0] rem_o,
    output reg         done_o
);

    `include "t425_algorithms.vh"
    generate
        if ((DIV_ALGORITHM != DIVIDER_NONRESTORING) &&
            (DIV_ALGORITHM != DIVIDER_NONRESTORING_2BIT) &&
            (DIV_ALGORITHM != DIVIDER_NONRESTORING_4BIT)) begin : g_invalid_algorithm
            invalid_div_algorithm invalid_configuration();
        end
    endgenerate
    reg        running;
    reg [33:0] rem_r;                   // signed working remainder, 34-bit
    reg [31:0] dv_r;                    // divisor
    reg [31:0] dd_r;                    // low dividend word, shifted left
    reg [30:0] quo_r;                   // quotient bits 0..30 before the last step
    reg [4:0]  cnt;                     // step counter, 0..31

    // Divisor zero-extended to 34 bits: positive as a two's-complement value
    // (its magnitude is at most 2^32-1, so bit 33 is clear).
    wire [33:0] dv34 = {2'b0, dv_r};

    // Arithmetic left shift by one place, bringing in the next low-word bit.
    // Bit 33 is the working remainder's sign; |R| < divisor <= 2^32-1, so the
    // shift cannot overflow the 34-bit field.
    wire [33:0] rem_sh = {rem_r[32:0], dd_r[31]};

    // Add or subtract per the previous sign; q is the *new* sign (1 = R>=0).
    wire [33:0] rem_sum = rem_r[33] ? (rem_sh + dv34) : (rem_sh - dv34);
    wire        q_bit   = ~rem_sum[33];

    // Two cascaded radix-2 recurrences emit two bits per clock. The
    // quotient and remainder share both arithmetic stages.
    wire [33:0] rem_sh2 = {rem_sum[32:0], dd_r[30]};
    wire [33:0] rem_sum2 = rem_sum[33] ? (rem_sh2 + dv34) : (rem_sh2 - dv34);
    wire q_bit2 = ~rem_sum2[33];
    // Two further fixed-width stages preserve the recovered recurrence,
    // including raw outputs for zero divisors and overflowing high words.
    wire [33:0] rem_sh3 = {rem_sum2[32:0], dd_r[29]};
    wire [33:0] rem_sum3 = rem_sum2[33] ? (rem_sh3 + dv34) : (rem_sh3 - dv34);
    wire q_bit3 = ~rem_sum3[33];
    wire [33:0] rem_sh4 = {rem_sum3[32:0], dd_r[28]};
    wire [33:0] rem_sum4 = rem_sum3[33] ? (rem_sh4 + dv34) : (rem_sh4 - dv34);
    wire q_bit4 = ~rem_sum4[33];
    localparam integer BITS_PER_CLOCK =
        (DIV_ALGORITHM == DIVIDER_NONRESTORING_4BIT) ? 4 :
        (DIV_ALGORITHM == DIVIDER_NONRESTORING_2BIT) ? 2 : 1;
    localparam [4:0] STEP_INCREMENT =
        (BITS_PER_CLOCK == 4) ? 5'd4 : (BITS_PER_CLOCK == 2) ? 5'd2 : 5'd1;
    localparam [4:0] LAST_STEP =
        (BITS_PER_CLOCK == 4) ? 5'd28 : (BITS_PER_CLOCK == 2) ? 5'd30 : 5'd31;
    wire [33:0] rem_next = (BITS_PER_CLOCK == 4) ? rem_sum4 :
                          (BITS_PER_CLOCK == 2) ? rem_sum2 : rem_sum;
    // Correct the final negative remainder once, after all 32 steps.
    wire [31:0] rem_finish = rem_next[33] ? (rem_next[31:0] + dv_r) :
                                                         rem_next[31:0];
    wire [31:0] quotient_next = (BITS_PER_CLOCK == 4) ?
        {quo_r[27:0], q_bit, q_bit2, q_bit3, q_bit4} :
        (BITS_PER_CLOCK == 2) ? {quo_r[29:0], q_bit, q_bit2} : {quo_r, q_bit};

    always @(posedge clk_i) begin
        done_o <= 1'b0;
        if (rst_i) begin
            // Reset the control/accumulator state (docs/maintenance.md reset
            // discipline); the unit is idle and quot/rem read zero.
            running <= 1'b0;
            rem_r   <= 34'h0;
            dv_r    <= 32'h0;
            dd_r    <= 32'h0;
            quo_r   <= 31'h0;
            cnt     <= 5'd0;
            quot_o  <= 64'h0;
            rem_o   <= 32'h0;
        end else if (start_i) begin
            // Div/rem arrive with a zero high word (R starts at 0); ldiv
            // starts R at the high word so the same 32 steps divide (C:B)/A.
            rem_r   <= {2'b0, dividend_i[63:32]};
            dv_r    <= divisor_i;
            dd_r    <= dividend_i[31:0];
            quo_r   <= 31'h0;
            cnt     <= 5'd0;
            running <= 1'b1;
        end else if (running) begin
            rem_r <= rem_next;
            quo_r <= quotient_next[30:0];
            dd_r  <= dd_r << BITS_PER_CLOCK;
            cnt   <= cnt + STEP_INCREMENT;
            if (cnt == LAST_STEP) begin
                quot_o  <= {32'b0, quotient_next};   // 32-bit quotient
                rem_o   <= rem_finish;
                running <= 1'b0;
                done_o  <= 1'b1;
            end
        end
    end

endmodule

`default_nettype wire
