// t425_mul - iterative shift-add multiplier: 32x32 + 32 -> 64.
//
// One small unit serves all three multiply instructions (mul, prod, lmul).
// Two's-complement products have the same low 64 bits as unsigned products
// (mod 2^64), so no magnitude/sign fixup is needed anywhere:
//   mul/prod: A := product[31:0], B := C; mul flags overflow when the high
//             word is not the sign extension of the low word
//   lmul:     (B:A) := (Breg*Areg + Creg), unsigned, no error rule
//
// The unit takes ~33 cycles per multiply (historical T425 microcode takes
// ~39); cycle counts are our own choice (instruction-accurate, not
// cycle-exact - see PLAN.md). The request/done interface matches t425_div
// so Phase 6 performance work can substitute a faster (DSP / pipelined)
// implementation without touching the core.
//
// Area note (yosys, same script on both trees): the core with a
// combinational 32x32 multiplier synthesises to 34,393 generic cells;
// with this iterative unit the core is 25,921 + 1,358 here = 27,279
// (-20.7%). See PLAN.md Phase 2 note.

`default_nettype none

module t425_mul (
    input  wire        clk_i,
    input  wire        rst_i,        // synchronous, active-high
    input  wire        start_i,
    input  wire [31:0] a_i,        // multiplicand (Breg)
    input  wire [31:0] b_i,        // multiplier (Areg), bit-scanned
    input  wire [31:0] add_i,      // carry-in: Creg for lmul, 0 for mul/prod
    output reg  [63:0] product_o,
    output reg         done_o
);

    reg        running;             // only start_i sets it: no self-start
    reg [63:0] acc_q;               // running sum; starts at add_i
    reg [63:0] addend_q;            // a_i << k (64-bit so shifted bits survive)
    reg [31:0] mplier_q;            // bit-scanned multiplier
    reg [5:0]  iter_q;              // iteration counter, terminal value 32

    always @(posedge clk_i) begin
        done_o <= 1'b0;
        if (rst_i) begin
            // Reset the control/accumulator state (docs/maintenance.md reset
            // discipline); the unit is idle.
            running   <= 1'b0;
            acc_q     <= 64'h0;
            addend_q  <= 64'h0;
            mplier_q  <= 32'h0;
            iter_q    <= 6'd0;
            product_o <= 64'h0;
        end else if (start_i) begin
            acc_q     <= {32'b0, add_i};
            addend_q  <= {32'b0, a_i};
            mplier_q  <= b_i;
            iter_q    <= 6'd0;
            running   <= 1'b1;
        end else if (running) begin
            if (mplier_q[0]) begin
                acc_q <= acc_q + addend_q;
            end
            addend_q <= addend_q << 1;
            mplier_q <= mplier_q >> 1;
            iter_q   <= iter_q + 6'd1;
            if (iter_q == 6'd31) begin
                product_o <= acc_q + (mplier_q[0] ? addend_q : 64'h0);
                running   <= 1'b0;
                done_o    <= 1'b1;
            end
        end
    end

endmodule

`default_nettype wire
