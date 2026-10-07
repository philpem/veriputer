// t425_core - Phase 2a integer core: boot/fetch/decode/execute of the direct
// (primary) instruction set plus the pfix/nfix prefix machinery, with the
// 4KB on-chip RAM. Secondary (opr) instructions are not implemented yet:
// they raise a fatal error (Phase 2b adds them).
//
// Semantics follow the T414 high-level microcode (docs/external/t414b.occ):
//   - instruction stream is byte-granular: byte = {function[7:4], operand[3:0]}
//   - Oreg := Oreg | operand; pfix: Oreg <<= 4; nfix: Oreg = ~((Oreg<<4)|0xF)
//   - Oreg cleared after every non-prefix instruction (main loop, line 2207)
//   - ldl/stl/ldlp index Wptr+4*op; ldnl/stnl index A+4*op; j/cj/call take
//     byte offsets from the next instruction address
//   - call pushes C,B,A,ret at Wptr-4..-16, Wptr -= 16, A := return address
//
// The commit-trace and write-channel interfaces are the harness contract
// (see PLAN.md); cycle counts are our own (instruction-accurate, not
// cycle-exact).
//
// STATE MACHINE OVERVIEW
// ----------------------
//   reset --> StFetch --(word from RAM)--> StDecode
//   StDecode: consume byte at ibyte
//     pfix/nfix --> stay in StDecode (or StFetch on word boundary)
//     all others -> latch exe_fn/exe_op, then:
//       j, cj(taken) --> StFetch   (target = next insn addr + operand)
//       call         --> StCallw (4 pushes) --> StFetch
//       ldl/ldnl     --> StRead  (1 RAM read) --> StDecode
//       stl/stnl     --> StWrite (RAM write)  --> StDecode
//       ldc/ldlp/adc/ldnlp/ajw/eqc, cj(not taken) --> StDecode
//       opr, off-RAM address --> StError (fatal halt, error output high)
//   Every StDecode->exec edge advances ibyte; when ibyte wraps past 3 the
//   next fetch reads the following word.
//
// COMMIT-PATH INVARIANT (each path that ends an instruction MUST):
//   1. clear oreg
//   2. pulse trace_valid_o with POST-execution values (pc = insn_pc,
//      which holds the instruction's first byte address)
//   3. set insn_first (so the next decode re-latches insn_pc)
//   4. advance ibyte, or set fetch_addr/fetch_ibyte and restart StFetch
// The trace-diff regression (make test) enforces all four; Phase 2a
// debugging found one bug of each species. See docs/maintenance.md.

`default_nettype none

module t425_core #(
    // 2a sim entry: code at RAM base, workspace at RAM top growing down.
    // The real boot convention (Wptr := MinInt, pushes land in external
    // memory) arrives with boot-from-link in Phase 4.
    parameter ENTRY_IPTR = 32'h8000_0000,
    parameter ENTRY_WPTR = 32'h8000_1000
)(
    input  wire        clk_i,
    input  wire        rst_i,   // synchronous, active-high (see header note)

    // on-chip RAM (combinational read, sync write)
    output wire [31:0] ram_raddr_o,
    input  wire [31:0] ram_rdata_i,
    output reg         ram_wr_o,
    output reg  [31:0] ram_waddr_o,
    output wire [3:0]  ram_wbe_o,
    output reg  [31:0] ram_wdata_o,

    // instruction-commit trace (one pulse per committed instruction)
    output reg         trace_valid_o,
    output reg  [31:0] trace_pc_o,
    output reg  [3:0]  trace_fn_o,
    output reg  [31:0] trace_op_o,
    output reg  [31:0] trace_a_o,
    output reg  [31:0] trace_b_o,
    output reg  [31:0] trace_c_o,
    output reg  [31:0] trace_wptr_o,

    // write channel (one pulse per write; harness collects; wr_be lanes:
    // 4'hF = word, else a single byte lane - the record granularity follows)
    output reg         wr_valid_o,
    output reg  [31:0] wr_addr_o,
    output reg  [31:0] wr_data_o,
    output wire [3:0]  wr_be_o,

    output wire        error_o                // fatal halt (unimplemented op / bad address)
);

    // ------------------------------------------------------------------
    // states
    // FSM states (LowRISC enum-value naming; the register is a plain reg)
    localparam [3:0] StFetch  = 4'd0,   // capture instruction word
                     StDecode = 4'd1,   // consume one byte: prefix or exec
                     StWrite  = 4'd2,   // stl/stnl/sb write cycle
                     StCallw  = 4'd3,   // call: 4 write cycles
                     StRead   = 4'd4,   // ldl/ldnl/lb/ret read cycle
                     StError  = 4'd5,   // fatal halt
                     StDiv    = 4'd6,   // div/rem/ldiv: wait for the divider
                     StMove   = 4'd7;   // move: one byte per cycle

    // architectural registers
    reg [31:0] areg, breg, creg, wptr, oreg;

    // fetch state
    reg [31:0] ireg;                    // current instruction word
    reg [31:0] ibase;                   // word-aligned address of ireg
    reg [1:0]  ibyte;                   // next byte index within ireg
    reg [31:0] fetch_addr;              // word address for next fetch
    reg [1:0]  fetch_ibyte;             // byte offset for next fetch
    reg        insn_first;              // next byte starts a new instruction
    reg [31:0] insn_pc;                 // first byte address of current insn

    // decode/exec latches
    reg [3:0]  exe_fn;
    reg [31:0] exe_op;                  // full accumulated operand
    reg [31:0] exe_next;                // next-instruction address (for j/cj/call)
    reg [31:0] rd_addr;
    reg [1:0]  call_idx;
    reg [3:0]  wr_be_r;                 // lane mask for the current write

    // move (0x4A): copy A bytes from B to C, one byte per cycle
    reg [31:0] mv_src, mv_dst, mv_len;

    // divider (div/rem/ldiv): t425_div instance, inputs latched at decode
    reg        div_start_r;
    reg        div_sign_b, div_sign_q;  // result sign fixups for div/rem
    wire       div_done;
    /* verilator lint_off UNUSEDSIGNAL */
    wire [63:0] div_q;                  // upper bits zero for div/rem
    /* verilator lint_on UNUSEDSIGNAL */
    wire [31:0] div_r;
    reg [63:0] div_dd_r;
    reg [31:0] div_dv_r;
    reg        div_err_r;               // latched error rule (see StDiv)

    reg [3:0]  state;
    reg        err_flag;                    // architectural error flag (testerr reads it)
    reg        halterr;                     // halt-on-error flag (sethalterr family)

    // ------------------------------------------------------------------
    // decode-time wires (values for the byte being decoded now)
    wire [7:0]  dbyte     = ireg[8*ibyte +: 8];
    wire [3:0]  dfn       = dbyte[7:4];
    wire [3:0]  dopn      = dbyte[3:0];
    wire [31:0] op_now    = oreg | {28'b0, dopn};        // accumulated operand
    wire [31:0] next_now  = (ibyte == 2'd3) ? (ibase + 32'd4)
                                            : (ibase + 32'd1 + {30'b0, ibyte});
    wire [31:0] pc_now    = ibase + {30'b0, ibyte};
    wire [31:0] tgt_now   = next_now + op_now;           // j/cj/call target
    wire [31:0] a_local   = wptr + (op_now << 2);        // ldl/stl/ldlp
    wire [31:0] a_nonloc  = areg + (op_now << 2);        // ldnl/stnl

    // ------------------------------------------------------------------
    // secondary-op datapath (2b). For `opr` instructions op_now carries the
    // secondary *number*; the data operands are areg/breg/creg. The
    // dividers and the 64-bit multiplier are combinational for Phase 2b
    // (correctness first); Phase 6d can retime or resource-share them.
    wire [32:0] add_t  = {breg[31], breg} + {areg[31], areg};
    wire        add_ovf = add_t[32] != add_t[31];
    wire [32:0] sub_t  = {breg[31], breg} - {areg[31], areg};
    wire        sub_ovf = sub_t[32] != sub_t[31];
    // norm (0x19): left-shift the 64-bit (B:A) until the MSB is set;
    // C := shift count, (B:A) := normalised value; (B:A)==0 -> C := 64
    wire [63:0] norm_v = {breg, areg};
    wire        norm_zero = (norm_v == 64'h0);
    wire [5:0]  norm_shift = 6'd63 - msb64(norm_v);
    wire [63:0] norm_r = norm_v << norm_shift;

    wire [32:0] ladd_t = {breg[31], breg} + {areg[31], areg} + {32'b0, creg[0]};
    wire        ladd_ovf = ladd_t[32] != ladd_t[31];
    wire [32:0] lsub_t = {breg[31], breg} - {areg[31], areg} - {32'b0, creg[0]};
    wire        lsub_ovf = lsub_t[32] != lsub_t[31];
    wire [63:0] mul64  = breg * areg;
    wire        mul_ovf = (|mul64[63:32]) &&
                          (mul64[63:32] != (mul64[31] ? 32'hFFFFFFFF : 32'h0));
    wire [63:0] lmul_p  = mul64 + {32'b0, creg};             // 32x32+32 -> 64
    wire signed [31:0] shr_v = $signed(breg) >>> areg[5:0];
    wire signed [31:0] wcnt_v = $signed(areg) >>> 2;
    wire [63:0] lshift_t = {creg, breg};
    // move: source byte (from the src lane of the word being read) placed
    // at the dst lane of the written word
    wire [7:0] mv_byte = ram_rdata_i[8*mv_src[1:0] +: 8];

    // div/rem magnitudes: |MinInt| = 2^31 fits unsigned 32 bits
    wire [31:0] div_mag = (breg == 32'h80000000) ? 32'h80000000 :
                          (breg[31] ? (-breg) : breg);
    wire [31:0] div_dv_mag = (areg == 32'h80000000) ? 32'h80000000 :
                             (areg[31] ? (-areg) : areg);
    // div/rem error rule: divisor = 0, or MinInt / -1 (undefined result)
    wire        div_err_wire = div_dv_mag == 32'h0 ||
                               (div_mag == 32'h80000000 && div_dv_mag == 32'h1);
    wire        lshift_ok = (areg <= 32'd64);                // >64: no change
    wire [63:0] lshl_r  = lshift_t << areg[6:0];
    wire [63:0] lshr_r  = lshift_t >> areg[6:0];
    wire [32:0] lsum_t  = {1'b0, breg} + {1'b0, areg} + {32'b0, creg[0]};
    wire [32:0] ldiff_t = {1'b0, breg} - {1'b0, areg} - {32'b0, creg[0]};

    // ------------------------------------------------------------------
    // secondary instruction effects (dfn == opr): next register values.
    // Semantics per t414b.occ Secondary(); defaults keep the stack. The
    // shared commit in StDecode applies these and pulses the trace once.
    // Unimplemented secondary numbers (move, norm, scheduler/channel ops,
    // lb/sb/ret - those need extra cycles) leave sec_known low -> StError.
    localparam [31:0] SEC_ADD   = 32'h05, SEC_SUB   = 32'h0C,
                      SEC_MUL   = 32'h53, SEC_GT    = 32'h09,
                      SEC_DIFF  = 32'h04, SEC_SUM   = 32'h52,
                      SEC_PROD  = 32'h08, SEC_AND   = 32'h46,
                      SEC_OR    = 32'h4B, SEC_XOR   = 32'h33,
                      SEC_NOT   = 32'h32, SEC_SHL   = 32'h41,
                      SEC_SHR   = 32'h40, SEC_BSUB  = 32'h02,
                      SEC_WSUB  = 32'h0A, SEC_BCNT  = 32'h34,
                      SEC_WCNT  = 32'h3F, SEC_CSUB0 = 32'h13,
                      SEC_CCNT1 = 32'h4D, SEC_SETERR = 32'h10,
                      SEC_TESTERR = 32'h29, SEC_XWORD = 32'h3A,
                      SEC_CWORD = 32'h56, SEC_XDBLE = 32'h1D,
                      SEC_CSNGL = 32'h4C, SEC_LADD  = 32'h16,
                      SEC_LSUB  = 32'h38, SEC_LSUM  = 32'h37,
                      SEC_LDIFF = 32'h4F, SEC_LMUL  = 32'h31,
                      SEC_LSHL  = 32'h36,
                      SEC_LSHR  = 32'h35, SEC_RET   = 32'h20,
                      SEC_REV   = 32'h00, SEC_LDPI   = 32'h1B,
                      SEC_GAJW  = 32'h3C, SEC_GCALL  = 32'h06,
                      SEC_MINT  = 32'h42,
                      SEC_MOVE  = 32'h4A, SEC_NORM   = 32'h19,
                      SEC_LB    = 32'h01, SEC_SB     = 32'h3B,
                      SEC_DIVX  = 32'h2C, SEC_REMX   = 32'h1F,
                      SEC_LDIVX = 32'h1A, SEC_CLRHALTERR = 32'h57,
                      SEC_SETHALTERR = 32'h58, SEC_TESTHALTERR = 32'h59;

    reg        sec_known;
    reg        sec_err;
    reg [31:0] sec_a, sec_b, sec_c;

    always @* begin
        sec_known = 1'b0;
        sec_err   = 1'b0;
        sec_a = areg; sec_b = breg; sec_c = creg;
        case (op_now)
            SEC_ADD: begin
                sec_a = add_t[31:0]; sec_b = creg; sec_err = add_ovf; sec_known = 1'b1;
            end
            SEC_SUB: begin
                sec_a = sub_t[31:0]; sec_b = creg; sec_err = sub_ovf; sec_known = 1'b1;
            end
            SEC_MUL: begin
                sec_a = mul64[31:0]; sec_b = creg; sec_err = mul_ovf; sec_known = 1'b1;
            end
            SEC_GT: begin
                sec_a = ($signed(breg) > $signed(areg)) ? 32'd1 : 32'd0;
                sec_b = creg; sec_known = 1'b1;
            end
            SEC_DIFF: begin
                sec_a = breg - areg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_SUM: begin
                sec_a = breg + areg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_PROD: begin
                sec_a = breg * areg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_AND: begin
                sec_a = areg & breg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_OR: begin
                sec_a = breg | areg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_XOR: begin
                sec_a = breg ^ areg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_NOT: begin
                sec_a = ~areg; sec_known = 1'b1;
            end
            SEC_SHL: begin
                sec_a = (areg <= 32'd32) ? (breg << areg[5:0]) : 32'h0;
                sec_b = creg; sec_known = 1'b1;
            end
            SEC_SHR: begin
                sec_a = (areg <= 32'd32) ? shr_v : 32'h0;
                sec_b = creg; sec_known = 1'b1;
            end
            SEC_BSUB: begin
                sec_a = areg + breg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_WSUB: begin
                sec_a = areg + (breg << 2); sec_b = creg; sec_known = 1'b1;
            end
            SEC_BCNT: begin
                sec_a = areg << 2; sec_known = 1'b1;
            end
            SEC_WCNT: begin
                sec_c = breg; sec_b = areg & 32'h3;
                sec_a = wcnt_v; sec_known = 1'b1;
            end
            SEC_CSUB0: begin
                if (breg >= areg) sec_err = 1'b1;          // unsigned compare
                sec_a = breg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_CCNT1: begin
                if ((breg == 32'h0) || (breg > areg)) sec_err = 1'b1;   // unsigned
                sec_a = breg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_SETERR: begin
                sec_err = 1'b1; sec_known = 1'b1;
            end
            SEC_TESTERR: begin
                sec_a = err_flag ? 32'd0 : 32'd1;          // FALSE if set
                sec_b = areg; sec_c = breg; sec_known = 1'b1;
            end
            SEC_XWORD: begin
                sec_a = ((areg & 32'hFFFFFFFF) < op_now) ? areg
                                                        : ((areg & 32'hFFFFFFFF) - 2 * op_now);
                sec_b = creg; sec_known = 1'b1;
            end
            SEC_CWORD: begin
                // AND-shape range check; see FINDINGS.md F2
                if (((areg & 32'hFFFFFFFF) >= op_now) &&
                    ((areg & 32'hFFFFFFFF) < (-op_now)))
                    sec_err = 1'b1;
                sec_a = areg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_XDBLE: begin
                sec_c = breg;
                sec_b = areg[31] ? 32'hFFFFFFFF : 32'h0; sec_known = 1'b1;
            end
            SEC_CSNGL: begin
                if ((areg[31] && (breg != 32'hFFFFFFFF)) ||
                    (!areg[31] && (breg != 32'h0)))
                    sec_err = 1'b1;
                sec_b = creg; sec_known = 1'b1;
            end
            SEC_LADD: begin
                sec_a = ladd_t[31:0]; sec_err = ladd_ovf; sec_known = 1'b1;
            end
            SEC_LSUB: begin
                sec_a = lsub_t[31:0]; sec_err = lsub_ovf; sec_known = 1'b1;
            end
            SEC_LSUM: begin
                if (lsum_t > 33'h100000000) begin
                    sec_b = 32'h1; sec_a = lsum_t[31:0];
                end else begin
                    sec_b = 32'h0; sec_a = lsum_t[31:0];
                end
                sec_known = 1'b1;
            end
            SEC_LDIFF: begin
                if (ldiff_t[32] == 1'b0) begin
                    sec_b = 32'h0; sec_a = ldiff_t[31:0];
                end else begin
                    sec_b = 32'h1; sec_a = ldiff_t[31:0];
                end
                sec_known = 1'b1;
            end
            SEC_LMUL: begin
                sec_a = lmul_p[31:0]; sec_b = lmul_p[63:32]; sec_known = 1'b1;
            end
            SEC_LSHL: begin
                if (lshift_ok) begin
                    sec_a = lshl_r[31:0]; sec_b = lshl_r[63:32];
                end
                sec_known = 1'b1;
            end
            SEC_LSHR: begin
                if (lshift_ok) begin
                    sec_a = lshr_r[31:0]; sec_b = lshr_r[63:32];
                end
                sec_known = 1'b1;
            end
            SEC_REV: begin
                // reverse: swap A and B (via Oreg in the microcode)
                sec_a = breg; sec_b = areg; sec_known = 1'b1;
            end
            SEC_MINT: begin
                // minimum integer: push 0x80000000
                sec_c = breg; sec_b = areg; sec_a = 32'h80000000;
                sec_known = 1'b1;
            end
            SEC_LDPI: sec_known = 1'b1;    // routed: A := next insn addr + A
            SEC_GAJW: sec_known = 1'b1;    // routed: Wptr := A, A := old Wptr
            SEC_GCALL: sec_known = 1'b1;   // routed: jump to A, A := ret addr
            SEC_RET: begin
                // multi-cycle: StRead captures mem[Wptr]; its end-jump path
                // restores Wptr and refetches. Not handled by sec_a/b/c.
                sec_known = 1'b1;
            end
            SEC_MOVE: sec_known = 1'b1;    // StMove byte loop
            SEC_NORM: begin                // single cycle via norm_* wires
                if (norm_zero) begin
                    sec_c = 32'd64;        // A/B unchanged
                end else begin
                    sec_c = {26'h0, norm_shift};
                    sec_a = norm_r[31:0];
                    sec_b = norm_r[63:32];
                end
                sec_known = 1'b1;
            end
            SEC_LB: sec_known = 1'b1;      // StRead byte extract
            SEC_SB: sec_known = 1'b1;      // single-cycle byte write below
            SEC_DIVX: sec_known = 1'b1;    // StDiv (iterative divider)
            SEC_REMX: sec_known = 1'b1;
            SEC_LDIVX: sec_known = 1'b1;
            SEC_CLRHALTERR: begin
                sec_known = 1'b1;   // halterr cleared in the commit (flag reg)
            end
            SEC_SETHALTERR: begin
                sec_known = 1'b1;   // halterr set in the commit
            end
            SEC_TESTHALTERR: begin
                sec_a = halterr ? 32'd1 : 32'd0;
                sec_b = areg; sec_c = breg; sec_known = 1'b1;
            end
            default: sec_known = 1'b0;
        endcase
    end

    // latched values (for multi-cycle exec paths)
    wire [31:0] tgt_latch = exe_next + exe_op;

    /* verilator lint_off UNUSEDSIGNAL */
    function ram_ok(input [31:0] a);
        ram_ok = (a[31:12] == 20'h80000);
    endfunction
    /* verilator lint_on UNUSEDSIGNAL */

    function [5:0] msb64(input [63:0] v);  // position of the highest set bit
        integer i;
        begin
            msb64 = 6'd0;
            for (i = 0; i < 64; i = i + 1)
                if (v[i]) msb64 = i[5:0];
        end
    endfunction

    // adc signed-overflow
    wire [32:0] adc_sum = {areg[31], areg} + {op_now[31], op_now};
    wire        adc_ovf = adc_sum[32] != adc_sum[31];

    assign ram_raddr_o = (state == StRead)  ? rd_addr  :
                         (state == StMove)  ? mv_src  : fetch_addr;
    assign error_o     = (state == StError);

    assign ram_wbe_o = wr_be_r;
    assign wr_be_o   = wr_be_r;

    t425_div divider (
        .clk_i      (clk_i),
        .start_i    (div_start_r),
        .dividend_i (div_dd_r),
        .divisor_i  (div_dv_r),
        .quot_o     (div_q),
        .rem_o      (div_r),
        .done_o     (div_done)
    );

    always @(posedge clk_i) begin
        if (rst_i) begin
            state       <= StFetch;
            fetch_addr  <= ENTRY_IPTR & 32'hFFFFFFFC;
            fetch_ibyte <= ENTRY_IPTR[1:0];
            insn_first  <= 1'b1;
            areg <= 32'h0; breg <= 32'h0; creg <= 32'h0;
            oreg <= 32'h0; wptr <= ENTRY_WPTR;
            trace_valid_o <= 1'b0;
            wr_valid_o    <= 1'b0;
            ram_wr_o      <= 1'b0;
            wr_be_r     <= 4'hF;
            call_idx    <= 2'd0;
            err_flag    <= 1'b0;
            halterr     <= 1'b0;
            div_start_r <= 1'b0;
        end else begin
            trace_valid_o <= 1'b0;
            wr_valid_o    <= 1'b0;
            ram_wr_o      <= 1'b0;
            wr_be_r     <= 4'hF;    // word write unless a byte path overrides
            div_start_r <= 1'b0;

            case (state)
                // ------------------------------------------------------
                StFetch: begin
                    ireg  <= ram_rdata_i;
                    ibase <= fetch_addr;
                    ibyte <= fetch_ibyte;
                    state <= StDecode;
                end

                // ------------------------------------------------------
                StDecode: begin
                    if (insn_first) begin
                        insn_pc    <= pc_now;
                        insn_first <= 1'b0;
                    end
                    exe_next <= next_now;

                    if (dfn == 4'h2) begin                     // pfix
                        oreg <= op_now << 4;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr  <= ibase + 32'd4;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end
                    end else if (dfn == 4'h6) begin            // nfix
                        oreg  <= ~(((op_now << 4) & 32'hFFFFFFFF) | 32'h0000000F);
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr  <= ibase + 32'd4;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end

                    end else begin                             // execute
                        exe_fn <= dfn;
                        exe_op <= op_now;
                        case (dfn)
                            // j: unconditional jump (timeslice: Phase 3)
                            4'h0: begin
                                trace_valid_o <= 1'b1;
                                trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                trace_fn_o  <= dfn;
                                trace_op_o  <= op_now;
                                trace_a_o   <= areg; trace_b_o <= breg;
                                trace_c_o   <= creg; trace_wptr_o <= wptr;
                                oreg        <= 32'h0;
                                fetch_addr  <= tgt_now & 32'hFFFFFFFC;
                                fetch_ibyte <= tgt_now[1:0];
                                insn_first  <= 1'b1;
                                state       <= StFetch;
                            end

                            // ldc: push constant
                            4'h4: begin
                                creg <= breg; breg <= areg; areg <= op_now;
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                trace_valid_o <= 1'b1;
                                trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                trace_fn_o  <= dfn; trace_op_o <= op_now;
                                trace_a_o   <= op_now; trace_b_o <= areg; trace_c_o <= breg;
                                trace_wptr_o<= wptr;
                                ibyte <= ibyte + 2'd1;
                                if (ibyte == 2'd3) begin
                                    fetch_addr  <= ibase + 32'd4;
                                    fetch_ibyte <= 2'd0;
                                    state       <= StFetch;
                                end
                            end

                            // ldlp: push local pointer (wptr + 4*op)
                            4'h1: begin
                                creg <= breg; breg <= areg; areg <= a_local;
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                trace_valid_o <= 1'b1;
                                trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                trace_fn_o  <= dfn; trace_op_o <= op_now;
                                trace_a_o   <= a_local; trace_b_o <= areg; trace_c_o <= breg;
                                trace_wptr_o<= wptr;
                                ibyte <= ibyte + 2'd1;
                                if (ibyte == 2'd3) begin
                                    fetch_addr  <= ibase + 32'd4;
                                    fetch_ibyte <= 2'd0;
                                    state       <= StFetch;
                                end
                            end

                            // adc: add constant (overflow sets error flag)
                            4'h8: begin
                                areg <= adc_sum[31:0];
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                if (adc_ovf) err_flag <= 1'b1;
                                trace_valid_o <= 1'b1;
                                trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                trace_fn_o  <= dfn; trace_op_o <= op_now;
                                trace_a_o   <= adc_sum[31:0]; trace_b_o <= breg; trace_c_o <= creg;
                                trace_wptr_o<= wptr;
                                ibyte <= ibyte + 2'd1;
                                if (ibyte == 2'd3) begin
                                    fetch_addr  <= ibase + 32'd4;
                                    fetch_ibyte <= 2'd0;
                                    state       <= StFetch;
                                end
                            end

                            // ldnlp: A := A + 4*op
                            4'h5: begin
                                areg <= areg + (op_now << 2);
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                trace_valid_o <= 1'b1;
                                trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                trace_fn_o  <= dfn; trace_op_o <= op_now;
                                trace_a_o   <= areg + (op_now << 2);
                                trace_b_o   <= breg; trace_c_o <= creg;
                                trace_wptr_o<= wptr;
                                ibyte <= ibyte + 2'd1;
                                if (ibyte == 2'd3) begin
                                    fetch_addr  <= ibase + 32'd4;
                                    fetch_ibyte <= 2'd0;
                                    state       <= StFetch;
                                end
                            end

                            // ajw: Wptr := Wptr + 4*op
                            4'hB: begin
                                wptr <= wptr + (op_now << 2);
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                trace_valid_o <= 1'b1;
                                trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                trace_fn_o  <= dfn; trace_op_o <= op_now;
                                trace_a_o   <= areg; trace_b_o <= breg; trace_c_o <= creg;
                                trace_wptr_o<= wptr + (op_now << 2);
                                ibyte <= ibyte + 2'd1;
                                if (ibyte == 2'd3) begin
                                    fetch_addr  <= ibase + 32'd4;
                                    fetch_ibyte <= 2'd0;
                                    state       <= StFetch;
                                end
                            end

                            // eqc: A := (A == op)
                            4'hC: begin
                                areg <= (areg == op_now) ? 32'd1 : 32'd0;
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                trace_valid_o <= 1'b1;
                                trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                trace_fn_o  <= dfn; trace_op_o <= op_now;
                                trace_a_o   <= (areg == op_now) ? 32'd1 : 32'd0;
                                trace_b_o   <= breg; trace_c_o <= creg;
                                trace_wptr_o<= wptr;
                                ibyte <= ibyte + 2'd1;
                                if (ibyte == 2'd3) begin
                                    fetch_addr  <= ibase + 32'd4;
                                    fetch_ibyte <= 2'd0;
                                    state       <= StFetch;
                                end
                            end

                            // cj: jump if A == 0, else pop
                            4'hA: begin
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                trace_valid_o <= 1'b1;
                                trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                trace_fn_o  <= dfn; trace_op_o <= op_now;
                                trace_wptr_o<= wptr;
                                ibyte <= ibyte + 2'd1;
                                if (areg == 32'h0) begin
                                    trace_a_o   <= areg; trace_b_o <= breg; trace_c_o <= creg;
                                    fetch_addr  <= tgt_now & 32'hFFFFFFFC;
                                    fetch_ibyte <= tgt_now[1:0];
                                    insn_first  <= 1'b1;
                                    state       <= StFetch;
                                end else begin
                                    areg <= breg; breg <= creg;    // pop
                                    trace_a_o   <= breg; trace_b_o <= creg; trace_c_o <= creg;
                                    insn_first <= 1'b1;
                                    if (ibyte == 2'd3) begin
                                        fetch_addr  <= ibase + 32'd4;
                                        fetch_ibyte <= 2'd0;
                                        state       <= StFetch;
                                    end
                                end
                            end

                            // ldl: push mem[Wptr + 4*op]
                            4'h7: begin
                                if (!ram_ok(a_local)) begin
                                    state <= StError;
                                end else begin
                                    rd_addr <= a_local;
                                    state   <= StRead;
                                end
                            end

                            // ldnl: A := mem[A + 4*op]
                            4'h3: begin
                                if (!ram_ok(a_nonloc)) begin
                                    state <= StError;
                                end else begin
                                    rd_addr <= a_nonloc;
                                    state   <= StRead;
                                end
                            end

                            // stl: mem[Wptr + 4*op] := A
                            4'hD: begin
                                if (!ram_ok(a_local)) begin
                                    state <= StError;
                                end else begin
                                    ram_wr_o    <= 1'b1;  wr_valid_o <= 1'b1;
                                    ram_waddr_o <= a_local; wr_addr_o <= a_local;
                                    ram_wdata_o <= areg;    wr_data_o <= areg;
                                    state     <= StWrite;
                                end
                            end

                            // stnl: mem[A + 4*op] := B
                            4'hE: begin
                                if (!ram_ok(a_nonloc)) begin
                                    state <= StError;
                                end else begin
                                    ram_wr_o    <= 1'b1;  wr_valid_o <= 1'b1;
                                    ram_waddr_o <= a_nonloc; wr_addr_o <= a_nonloc;
                                    ram_wdata_o <= breg;     wr_data_o <= breg;
                                    state     <= StWrite;
                                end
                            end

                            // ret: Iptr := mem[Wptr]; Wptr += 16
                            // (handled as a read; special end path in StRead)
                            // NOTE: SEC_RET case above marks it known.

                            // call: push C,B,A,ret; Wptr -= 16; A := ret; jump
                            4'h9: begin
                                if (!ram_ok(wptr - 32'd4)) begin
                                    state <= StError;
                                end else begin
                                    ram_wr_o    <= 1'b1;  wr_valid_o <= 1'b1;
                                    ram_waddr_o <= wptr - 32'd4;  wr_addr_o <= wptr - 32'd4;
                                    ram_wdata_o <= creg;          wr_data_o <= creg;
                                    call_idx  <= 2'd0;
                                    state     <= StCallw;
                                end
                            end

                            // opr: secondary instructions. Single-cycle ops
                            // commit through the shared path below; anything
                            // unimplemented (sec_known=0) is a fatal error.
                            4'hF: begin
                                if (!sec_known) begin
                                    state <= StError;
                                end else if (op_now == SEC_RET) begin
                                    exe_fn  <= 4'hF;
                                    exe_op  <= op_now;
                                    rd_addr <= wptr;    // return address slot
                                    state   <= StRead;
                                end else if (op_now == SEC_LB) begin
                                    // A := zero-extended byte at [A]
                                    if (!ram_ok(areg)) begin
                                        state <= StError;
                                    end else begin
                                        exe_fn  <= 4'hF;
                                        exe_op  <= op_now;
                                        rd_addr <= areg;
                                        state   <= StRead;
                                    end
                                end else if (op_now == SEC_SB) begin
                                    // [A] (byte lane A[1:0]) := B; A := C
                                    if (!ram_ok(areg)) begin
                                        state <= StError;
                                    end else begin
                                        ram_wr_o    <= 1'b1;  wr_valid_o <= 1'b1;
                                        ram_waddr_o <= areg & 32'hFFFFFFFC;
                                        wr_addr_o   <= areg & 32'hFFFFFFFC;
                                        ram_wdata_o <= breg << (8 * areg[1:0]);
                                        wr_data_o   <= breg << (8 * areg[1:0]);
                                        wr_be_r   <= 4'h1 << areg[1:0];
                                        areg      <= creg;   // sb: A := C
                                        oreg      <= 32'h0;
                                        insn_first<= 1'b1;
                                        trace_valid_o <= 1'b1;
                                        trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                        trace_fn_o  <= 4'hF; trace_op_o <= op_now;
                                        trace_a_o   <= creg; trace_b_o <= breg; trace_c_o <= creg;
                                        trace_wptr_o<= wptr;
                                        ibyte <= ibyte + 2'd1;
                                        if (ibyte == 2'd3) begin
                                            fetch_addr  <= ibase + 32'd4;
                                            fetch_ibyte <= 2'd0;
                                            state       <= StFetch;
                                        end
                                    end
                                end else if ((op_now == SEC_DIVX) ||
                                             (op_now == SEC_REMX) ||
                                             (op_now == SEC_LDIVX)) begin
                                    // div/rem: magnitudes with sign fixup after
                                    // ldiv: unsigned (C:B) / A
                                    exe_fn   <= 4'hF;
                                    exe_op   <= op_now;
                                    div_dd_r <= (op_now == SEC_LDIVX) ?
                                                {creg, breg} : {32'h0, div_mag};
                                    div_dv_r <= (op_now == SEC_LDIVX) ? areg : div_dv_mag;
                                    div_sign_b <= (op_now != SEC_LDIVX) && breg[31];
                                    div_sign_q <= (op_now == SEC_DIVX) &&
                                                  (breg[31] != areg[31]);
                                    div_err_r    <= (op_now == SEC_LDIVX) ?
                                                    (creg >= areg) : div_err_wire;
                                    div_start_r  <= 1'b1;
                                    state        <= StDiv;
                                end else if (op_now == SEC_MOVE) begin
                                    // copy A bytes from C (src) to B (dst),
                                    // one per cycle (t414b.occ arg order)
                                    mv_src <= creg;
                                    mv_dst <= breg;
                                    mv_len <= areg;
                                    exe_fn <= 4'hF;
                                    exe_op <= op_now;
                                    state  <= StMove;
                                end else if (op_now == SEC_LDPI) begin
                                    // ldpi: A := next-insn address + A
                                    areg <= next_now + areg;
                                    oreg <= 32'h0;
                                    insn_first <= 1'b1;
                                    trace_valid_o <= 1'b1;
                                    trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                    trace_fn_o  <= 4'hF; trace_op_o <= op_now;
                                    trace_a_o   <= next_now + areg;
                                    trace_b_o   <= breg; trace_c_o <= creg;
                                    trace_wptr_o<= wptr;
                                    ibyte <= ibyte + 2'd1;
                                    if (ibyte == 2'd3) begin
                                        fetch_addr  <= ibase + 32'd4;
                                        fetch_ibyte <= 2'd0;
                                        state       <= StFetch;
                                    end
                                end else if (op_now == SEC_GAJW) begin
                                    // gajw: Wptr := A, A := old Wptr
                                    wptr <= areg;
                                    areg <= wptr;
                                    oreg <= 32'h0;
                                    insn_first <= 1'b1;
                                    trace_valid_o <= 1'b1;
                                    trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                    trace_fn_o  <= 4'hF; trace_op_o <= op_now;
                                    trace_a_o   <= wptr; trace_b_o <= breg;
                                    trace_c_o   <= creg; trace_wptr_o <= areg;
                                    ibyte <= ibyte + 2'd1;
                                    if (ibyte == 2'd3) begin
                                        fetch_addr  <= ibase + 32'd4;
                                        fetch_ibyte <= 2'd0;
                                        state       <= StFetch;
                                    end
                                end else if (op_now == SEC_GCALL) begin
                                    // gcall: Iptr := A, A := return address
                                    fetch_addr  <= areg & 32'hFFFFFFFC;
                                    fetch_ibyte <= areg[1:0];
                                    areg        <= next_now;
                                    oreg        <= 32'h0;
                                    insn_first  <= 1'b1;
                                    trace_valid_o <= 1'b1;
                                    trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                    trace_fn_o  <= 4'hF; trace_op_o <= op_now;
                                    trace_a_o   <= next_now; trace_b_o <= breg;
                                    trace_c_o   <= creg; trace_wptr_o <= wptr;
                                    state     <= StFetch;
                                end else begin
                                    areg <= sec_a; breg <= sec_b; creg <= sec_c;
                                    if (sec_err) err_flag <= 1'b1;
                                    if (op_now == SEC_SETHALTERR)   halterr <= 1'b1;
                                    if (op_now == SEC_CLRHALTERR)   halterr <= 1'b0;
                                    if (op_now == SEC_TESTERR)     err_flag <= 1'b0;
                                    oreg <= 32'h0;
                                    insn_first <= 1'b1;
                                    trace_valid_o <= 1'b1;
                                    trace_pc_o  <= insn_first ? pc_now : insn_pc;
                                    trace_fn_o  <= 4'hF;
                                    trace_op_o  <= op_now;
                                    trace_a_o   <= sec_a; trace_b_o <= sec_b;
                                    trace_c_o   <= sec_c; trace_wptr_o <= wptr;
                                    ibyte <= ibyte + 2'd1;
                                    if (ibyte == 2'd3) begin
                                        fetch_addr  <= ibase + 32'd4;
                                        fetch_ibyte <= 2'd0;
                                        state       <= StFetch;
                                    end
                                end
                            end

                            default: state <= StError;
                        endcase
                    end
                end

                // ------------------------------------------------------
                // ldl/ldnl/ret read complete
                StRead: begin
                    oreg <= 32'h0;
                    insn_first <= 1'b1;
                    trace_valid_o <= 1'b1;
                    trace_pc_o  <= insn_pc;
                    trace_fn_o  <= exe_fn;
                    trace_op_o  <= exe_op;
                    trace_wptr_o<= wptr;
                    ibyte <= ibyte + 2'd1;
                    if ((exe_fn == 4'hF) && (exe_op == SEC_LB)) begin
                        // lb: A := zero-extended byte at [A]; B/C unchanged
                        areg <= (ram_rdata_i >> (8 * rd_addr[1:0])) & 32'h000000FF;
                        trace_a_o <= (ram_rdata_i >> (8 * rd_addr[1:0])) & 32'h000000FF;
                        trace_b_o <= breg; trace_c_o <= creg;
                        if (ibyte == 2'd3) begin
                            fetch_addr  <= ibase + 32'd4;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end else if ((exe_fn == 4'hF) && (exe_op == SEC_RET)) begin
                        // ret: Iptr := mem[Wptr]; Wptr += 16 (stack untouched)
                        wptr        <= wptr + 32'd16;
                        fetch_addr  <= ram_rdata_i & 32'hFFFFFFFC;
                        fetch_ibyte <= ram_rdata_i[1:0];
                        trace_a_o     <= areg; trace_b_o <= breg; trace_c_o <= creg;
                        trace_wptr_o  <= wptr + 32'd16;
                        state       <= StFetch;
                    end else begin
                        if (exe_fn == 4'h7) begin              // ldl: push
                            creg <= breg; breg <= areg; areg <= ram_rdata_i;
                            trace_a_o <= ram_rdata_i; trace_b_o <= areg; trace_c_o <= breg;
                        end else begin                         // ldnl: overwrite A
                            areg <= ram_rdata_i;
                            trace_a_o <= ram_rdata_i; trace_b_o <= breg; trace_c_o <= creg;
                        end
                        if (ibyte == 2'd3) begin
                            fetch_addr  <= ibase + 32'd4;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end
                end

                // ------------------------------------------------------
                // div/rem/ldiv: divider done; commit per the latched op
                //   div: A := signed(B/A), B := C; error -> A unchanged
                //   rem: A := signed(B rem A) (dividend sign), B := C
                //   ldiv: A := quotient, B := remainder; error -> unchanged
                StDiv: begin
                    if (div_done) begin
                        if (div_err_r) err_flag <= 1'b1;
                        oreg <= 32'h0;
                        insn_first <= 1'b1;
                        trace_valid_o <= 1'b1;
                        trace_pc_o  <= insn_pc;
                        trace_fn_o  <= 4'hF;
                        trace_op_o  <= exe_op;
                        trace_wptr_o<= wptr;
                        ibyte <= ibyte + 2'd1;
                        if (exe_op == SEC_LDIVX) begin
                            if (!div_err_r) begin
                                areg <= div_q[31:0];
                                breg <= div_r;
                            end
                            trace_a_o <= div_err_r ? areg : div_q[31:0];
                            trace_b_o <= div_err_r ? breg : div_r;
                            trace_c_o <= creg;
                        end else begin
                            if (!div_err_r) begin
                                areg <= (exe_op == SEC_DIVX) ?
                                        (div_sign_q ? -div_q[31:0] : div_q[31:0]) :
                                        (div_sign_b ? -div_r : div_r);
                            end
                            breg <= creg;   // B := C regardless of the error rule
                            trace_a_o <= div_err_r ? areg :
                                       ((exe_op == SEC_DIVX) ?
                                        (div_sign_q ? -div_q[31:0] : div_q[31:0]) :
                                        (div_sign_b ? -div_r : div_r));
                            trace_b_o <= creg;
                            trace_c_o <= creg;
                        end
                        if (ibyte == 2'd3) begin
                            fetch_addr  <= ibase + 32'd4;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end
                end

                // ------------------------------------------------------
                // move: one byte per cycle from mv_src to mv_dst until
                // mv_len reaches zero; A/B/C unchanged (params by value)
                StMove: begin
                    if (mv_len == 32'h0) begin
                        oreg <= 32'h0;
                        insn_first <= 1'b1;
                        trace_valid_o <= 1'b1;
                        trace_pc_o  <= insn_pc;
                        trace_fn_o  <= 4'hF;
                        trace_op_o  <= exe_op;
                        trace_a_o   <= areg; trace_b_o <= breg; trace_c_o <= creg;
                        trace_wptr_o<= wptr;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr  <= ibase + 32'd4;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end else begin
                        // ram_rdata_i holds mem[mv_src & ~3] (see raddr mux);
                        // extract the source lane, write it to the dst lane
                        ram_wr_o    <= 1'b1;
                        wr_valid_o  <= 1'b1;
                        ram_waddr_o <= mv_dst & 32'hFFFFFFFC;
                        wr_addr_o   <= mv_dst & 32'hFFFFFFFC;
                        ram_wdata_o <= {24'h0, mv_byte} << (8 * mv_dst[1:0]);
                        wr_data_o   <= {24'h0, mv_byte} << (8 * mv_dst[1:0]);
                        wr_be_r   <= 4'h1 << mv_dst[1:0];
                        mv_src    <= mv_src + 32'd1;
                        mv_dst    <= mv_dst + 32'd1;
                        mv_len    <= mv_len - 32'd1;
                    end
                end

                // ------------------------------------------------------
                // stl/stnl write complete
                StWrite: begin
                    oreg <= 32'h0;
                    insn_first <= 1'b1;
                    trace_valid_o <= 1'b1;
                    trace_pc_o  <= insn_pc;
                    trace_fn_o  <= exe_fn;
                    trace_op_o  <= exe_op;
                    trace_wptr_o<= wptr;
                    ibyte <= ibyte + 2'd1;
                    if (exe_fn == 4'hD) begin                  // stl: pop
                        areg <= breg; breg <= creg;
                        trace_a_o <= breg; trace_b_o <= creg; trace_c_o <= creg;
                    end else begin                             // stnl: A := C
                        areg <= creg;
                        trace_a_o <= creg; trace_b_o <= breg; trace_c_o <= creg;
                    end
                    if (ibyte == 2'd3) begin
                        fetch_addr  <= ibase + 32'd4;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // ------------------------------------------------------
                // call: four pushes, then jump
                StCallw: begin
                    if (call_idx == 2'd3) begin
                        wptr <= wptr - 32'd16;
                        areg <= exe_next;
                        oreg <= 32'h0;
                        insn_first <= 1'b1;
                        trace_valid_o <= 1'b1;
                        trace_pc_o  <= insn_pc;
                        trace_fn_o  <= exe_fn;
                        trace_op_o  <= exe_op;
                        trace_a_o   <= exe_next;
                        trace_b_o   <= breg; trace_c_o <= creg;
                        trace_wptr_o<= wptr - 32'd16;
                        fetch_addr  <= tgt_latch & 32'hFFFFFFFC;
                        fetch_ibyte <= tgt_latch[1:0];
                        insn_first  <= 1'b1;
                        state       <= StFetch;
                    end else begin
                        call_idx <= call_idx + 2'd1;
                        wr_valid_o <= 1'b1;
                        ram_wr_o   <= 1'b1;
                        case (call_idx)
                            2'd0: begin                        // push B @ Wptr-8
                                ram_waddr_o <= wptr - 32'd8;   wr_addr_o <= wptr - 32'd8;
                                ram_wdata_o <= breg;           wr_data_o <= breg;
                            end
                            2'd1: begin                        // push A @ Wptr-12
                                ram_waddr_o <= wptr - 32'd12;  wr_addr_o <= wptr - 32'd12;
                                ram_wdata_o <= areg;           wr_data_o <= areg;
                            end
                            default: begin                     // push ret @ Wptr-16
                                ram_waddr_o <= wptr - 32'd16;  wr_addr_o <= wptr - 32'd16;
                                ram_wdata_o <= exe_next;       wr_data_o <= exe_next;
                            end
                        endcase
                    end
                end

                // ------------------------------------------------------
                default: state <= StError;
            endcase
        end
    end

endmodule

`default_nettype wire
