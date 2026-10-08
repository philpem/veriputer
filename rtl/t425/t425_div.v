// t425_div - iterative restoring divider: unsigned 64-bit dividend by
// 32-bit divisor, 64 cycles per operation (no combinational divider: those
// hang synthesis tools and wreck the EP2C5 resource budget).
//
// Signed division (div/rem) is handled by the core: it divides magnitudes
// and applies the sign to the results, matching the T414 microcode:
//   div: error if divisor=0 or (dividend=MinInt and divisor=-1); A := B/A
//        (truncating), B := C
//   rem: same error rule; A := B rem A (sign of dividend), B := C
//   ldiv: unsigned (C:B) / A; error if C >= A; A := quotient, B := remainder
//
// One start pulse begins a 64-cycle shift-subtract; `done` pulses for one
// cycle with `quot`/`rem` valid. New starts are ignored while busy.

`default_nettype none

// Style note: this project follows the LowRISC Verilog style guide's
// Verilog-2001-compatible subset (no `logic`/`always_ff` - see
// docs/maintenance.md). Reset is synchronous active-high (rst_i), a
// documented deviation from the guide's active-low default: it keeps
// register initialisation BRAM-friendly on the target FPGAs.
module t425_div (
    input  wire        clk_i,
    input  wire        rst_i,        // synchronous, active-high
    input  wire        start_i,
    input  wire [63:0] dividend_i,
    input  wire [31:0] divisor_i,
    output reg  [63:0] quot_o,
    output reg  [31:0] rem_o,
    output reg         done_o
);

    reg        running;
    reg [63:0] dd_r;                    // dividend, shifted left each cycle
    reg [31:0] dv_r;                    // divisor
    /* verilator lint_off UNUSEDSIGNAL */
    reg [32:0] rem_r;                   // partial remainder (33 bits; bit 32 is the compare borrow)
    /* verilator lint_on UNUSEDSIGNAL */
    /* verilator lint_off UNUSEDSIGNAL */
    reg [63:0] quo_r;                   // bit 63 lands on the final shift
    /* verilator lint_on UNUSEDSIGNAL */
    reg [6:0]  cnt;                     // shift counter, 0..63

    wire [32:0] rem_sh = {rem_r[31:0], dd_r[63]};
    wire        rem_ge  = (rem_sh >= {1'b0, dv_r});

    wire [31:0] rem_out = rem_ge ? rem_sh[31:0] - dv_r : rem_sh[31:0];

    always @(posedge clk_i) begin
        done_o <= 1'b0;
        if (rst_i) begin
            // Reset the control/accumulator state (docs/maintenance.md reset
            // discipline); the unit is idle and quot/rem read zero.
            running <= 1'b0;
            dd_r    <= 64'h0;
            dv_r    <= 32'h0;
            rem_r   <= 33'h0;
            quo_r   <= 64'h0;
            cnt     <= 7'd0;
            quot_o  <= 64'h0;
            rem_o   <= 32'h0;
        end else if (start_i) begin
            dd_r    <= dividend_i;
            dv_r    <= divisor_i;
            rem_r   <= 33'h0;
            quo_r   <= 64'h0;
            cnt     <= 7'd0;
            running <= 1'b1;
        end else if (running) begin
            rem_r <= rem_ge ? (rem_sh - {1'b0, dv_r}) : rem_sh;
            quo_r <= {quo_r[62:0], rem_ge};
            dd_r  <= dd_r << 1;
            cnt   <= cnt + 7'd1;
            if (cnt == 7'd63) begin
                quot_o  <= {quo_r[62:0], rem_ge};   // post-shift quotient
                rem_o   <= rem_out;
                running <= 1'b0;
                done_o  <= 1'b1;
            end
        end
    end

endmodule

`default_nettype wire
