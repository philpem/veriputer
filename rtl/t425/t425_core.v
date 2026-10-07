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
//   reset --> S_FETCH --(word from RAM)--> S_DECODE
//   S_DECODE: consume byte at ibyte
//     pfix/nfix --> stay in S_DECODE (or S_FETCH on word boundary)
//     all others -> latch exe_fn/exe_op, then:
//       j, cj(taken) --> S_FETCH   (target = next insn addr + operand)
//       call         --> S_CALLW (4 pushes) --> S_FETCH
//       ldl/ldnl     --> S_READ  (1 RAM read) --> S_DECODE
//       stl/stnl     --> S_WRITE (RAM write)  --> S_DECODE
//       ldc/ldlp/adc/ldnlp/ajw/eqc, cj(not taken) --> S_DECODE
//       opr, off-RAM address --> S_ERROR (fatal halt, error output high)
//   Every S_DECODE->exec edge advances ibyte; when ibyte wraps past 3 the
//   next fetch reads the following word.
//
// COMMIT-PATH INVARIANT (each path that ends an instruction MUST):
//   1. clear oreg
//   2. pulse trace_valid with POST-execution values (pc = insn_pc,
//      which holds the instruction's first byte address)
//   3. set insn_first (so the next decode re-latches insn_pc)
//   4. advance ibyte, or set fetch_addr/fetch_ibyte and restart S_FETCH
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
    input  wire        clk,
    input  wire        reset,

    // on-chip RAM (combinational read, sync write)
    output wire [31:0] ram_raddr,
    input  wire [31:0] ram_rdata,
    output reg         ram_wr,
    output reg  [31:0] ram_waddr,
    output reg  [31:0] ram_wdata,

    // instruction-commit trace (one pulse per committed instruction)
    output reg         trace_valid,
    output reg  [31:0] trace_pc,
    output reg  [3:0]  trace_fn,
    output reg  [31:0] trace_op,
    output reg  [31:0] trace_a,
    output reg  [31:0] trace_b,
    output reg  [31:0] trace_c,
    output reg  [31:0] trace_wptr,

    // write channel (one pulse per RAM word write; harness collects)
    output reg         wr_valid,
    output reg  [31:0] wr_addr,
    output reg  [31:0] wr_data,

    output wire        error                 // fatal halt (unimplemented op / bad address)
);

    // ------------------------------------------------------------------
    // states
    localparam [2:0] S_FETCH  = 3'd0,   // capture instruction word
                     S_DECODE = 3'd1,   // consume one byte: prefix or exec
                     S_WRITE  = 3'd2,   // stl/stnl write cycle
                     S_CALLW  = 3'd3,   // call: 4 write cycles
                     S_READ   = 3'd4,   // ldl/ldnl read cycle
                     S_ERROR  = 3'd5;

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

    reg [2:0]  state;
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
    // secondary-op datapath (2b). The dividers and the 64-bit multiplier
    // are combinational for Phase 2b (correctness first); Phase 6d can
    // retime or resource-share them. op_now carries the secondary number.
    wire        div_err = (breg == 32'h80000000 && op_now == 32'hFFFFFFFF)
                          || (op_now == 32'h0);
    wire signed [31:0] sdiv_q = $signed(breg) / $signed(op_now);
    wire signed [31:0] srem_r = $signed(breg) % $signed(op_now);
    wire [63:0] lmul_p  = breg * op_now + creg;              // 32x32+32 -> 64
    wire [63:0] ldiv_t  = {creg, breg};                       // (C:B) / op
    wire        ldiv_err = (creg >= op_now);                 // unsigned
    wire [63:0] ldiv_q  = ldiv_t / op_now;
    wire [63:0] ldiv_r  = ldiv_t % op_now;
    wire [63:0] lshift_t = {creg, breg};
    wire [63:0] lshl_r  = lshift_t << op_now[5:0];
    wire [63:0] lshr_r  = lshift_t >> op_now[5:0];
    wire [32:0] lsum_t  = {1'b0, breg} + {1'b0, op_now} + {32'b0, creg[0]};
    wire [32:0] ldiff_t = {1'b0, breg} - {1'b0, op_now} - {32'b0, creg[0]};

    // latched values (for multi-cycle exec paths)
    wire [31:0] tgt_latch = exe_next + exe_op;

    /* verilator lint_off UNUSEDSIGNAL */
    function ram_ok(input [31:0] a);
        ram_ok = (a[31:12] == 20'h80000);
    endfunction
    /* verilator lint_on UNUSEDSIGNAL */

    // adc signed-overflow
    wire [32:0] adc_sum = {areg[31], areg} + {op_now[31], op_now};
    wire        adc_ovf = adc_sum[32] != adc_sum[31];

    assign ram_raddr = (state == S_READ) ? rd_addr : fetch_addr;
    assign error     = (state == S_ERROR);

    always @(posedge clk) begin
        if (reset) begin
            state       <= S_FETCH;
            fetch_addr  <= ENTRY_IPTR & 32'hFFFFFFFC;
            fetch_ibyte <= ENTRY_IPTR[1:0];
            insn_first  <= 1'b1;
            areg <= 32'h0; breg <= 32'h0; creg <= 32'h0;
            oreg <= 32'h0; wptr <= ENTRY_WPTR;
            trace_valid <= 1'b0;
            wr_valid    <= 1'b0;
            ram_wr      <= 1'b0;
            call_idx    <= 2'd0;
            err_flag    <= 1'b0;
        end else begin
            trace_valid <= 1'b0;
            wr_valid    <= 1'b0;
            ram_wr      <= 1'b0;

            case (state)
                // ------------------------------------------------------
                S_FETCH: begin
                    ireg  <= ram_rdata;
                    ibase <= fetch_addr;
                    ibyte <= fetch_ibyte;
                    state <= S_DECODE;
                end

                // ------------------------------------------------------
                S_DECODE: begin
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
                            state       <= S_FETCH;
                        end
                    end else if (dfn == 4'h6) begin            // nfix
                        oreg  <= ~(((op_now << 4) & 32'hFFFFFFFF) | 32'h0000000F);
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr  <= ibase + 32'd4;
                            fetch_ibyte <= 2'd0;
                            state       <= S_FETCH;
                        end

                    end else begin                             // execute
                        exe_fn <= dfn;
                        exe_op <= op_now;
                        case (dfn)
                            // j: unconditional jump (timeslice: Phase 3)
                            4'h0: begin
                                trace_valid <= 1'b1;
                                trace_pc  <= insn_first ? pc_now : insn_pc;
                                trace_fn  <= dfn;
                                trace_op  <= op_now;
                                trace_a   <= areg; trace_b <= breg;
                                trace_c   <= creg; trace_wptr <= wptr;
                                oreg        <= 32'h0;
                                fetch_addr  <= tgt_now & 32'hFFFFFFFC;
                                fetch_ibyte <= tgt_now[1:0];
                                insn_first  <= 1'b1;
                                state       <= S_FETCH;
                            end

                            // ldc: push constant
                            4'h4: begin
                                creg <= breg; breg <= areg; areg <= op_now;
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                trace_valid <= 1'b1;
                                trace_pc  <= insn_first ? pc_now : insn_pc;
                                trace_fn  <= dfn; trace_op <= op_now;
                                trace_a   <= op_now; trace_b <= areg; trace_c <= breg;
                                trace_wptr<= wptr;
                                ibyte <= ibyte + 2'd1;
                                if (ibyte == 2'd3) begin
                                    fetch_addr  <= ibase + 32'd4;
                                    fetch_ibyte <= 2'd0;
                                    state       <= S_FETCH;
                                end
                            end

                            // ldlp: push local pointer (wptr + 4*op)
                            4'h1: begin
                                creg <= breg; breg <= areg; areg <= a_local;
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                trace_valid <= 1'b1;
                                trace_pc  <= insn_first ? pc_now : insn_pc;
                                trace_fn  <= dfn; trace_op <= op_now;
                                trace_a   <= a_local; trace_b <= areg; trace_c <= breg;
                                trace_wptr<= wptr;
                                ibyte <= ibyte + 2'd1;
                                if (ibyte == 2'd3) begin
                                    fetch_addr  <= ibase + 32'd4;
                                    fetch_ibyte <= 2'd0;
                                    state       <= S_FETCH;
                                end
                            end

                            // adc: add constant (overflow sets error flag)
                            4'h8: begin
                                areg <= adc_sum[31:0];
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                if (adc_ovf) err_flag <= 1'b1;
                                trace_valid <= 1'b1;
                                trace_pc  <= insn_first ? pc_now : insn_pc;
                                trace_fn  <= dfn; trace_op <= op_now;
                                trace_a   <= adc_sum[31:0]; trace_b <= breg; trace_c <= creg;
                                trace_wptr<= wptr;
                                ibyte <= ibyte + 2'd1;
                                if (ibyte == 2'd3) begin
                                    fetch_addr  <= ibase + 32'd4;
                                    fetch_ibyte <= 2'd0;
                                    state       <= S_FETCH;
                                end
                            end

                            // ldnlp: A := A + 4*op
                            4'h5: begin
                                areg <= areg + (op_now << 2);
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                trace_valid <= 1'b1;
                                trace_pc  <= insn_first ? pc_now : insn_pc;
                                trace_fn  <= dfn; trace_op <= op_now;
                                trace_a   <= areg + (op_now << 2);
                                trace_b   <= breg; trace_c <= creg;
                                trace_wptr<= wptr;
                                ibyte <= ibyte + 2'd1;
                                if (ibyte == 2'd3) begin
                                    fetch_addr  <= ibase + 32'd4;
                                    fetch_ibyte <= 2'd0;
                                    state       <= S_FETCH;
                                end
                            end

                            // ajw: Wptr := Wptr + 4*op
                            4'hB: begin
                                wptr <= wptr + (op_now << 2);
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                trace_valid <= 1'b1;
                                trace_pc  <= insn_first ? pc_now : insn_pc;
                                trace_fn  <= dfn; trace_op <= op_now;
                                trace_a   <= areg; trace_b <= breg; trace_c <= creg;
                                trace_wptr<= wptr + (op_now << 2);
                                ibyte <= ibyte + 2'd1;
                                if (ibyte == 2'd3) begin
                                    fetch_addr  <= ibase + 32'd4;
                                    fetch_ibyte <= 2'd0;
                                    state       <= S_FETCH;
                                end
                            end

                            // eqc: A := (A == op)
                            4'hC: begin
                                areg <= (areg == op_now) ? 32'd1 : 32'd0;
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                trace_valid <= 1'b1;
                                trace_pc  <= insn_first ? pc_now : insn_pc;
                                trace_fn  <= dfn; trace_op <= op_now;
                                trace_a   <= (areg == op_now) ? 32'd1 : 32'd0;
                                trace_b   <= breg; trace_c <= creg;
                                trace_wptr<= wptr;
                                ibyte <= ibyte + 2'd1;
                                if (ibyte == 2'd3) begin
                                    fetch_addr  <= ibase + 32'd4;
                                    fetch_ibyte <= 2'd0;
                                    state       <= S_FETCH;
                                end
                            end

                            // cj: jump if A == 0, else pop
                            4'hA: begin
                                oreg <= 32'h0;
                                insn_first <= 1'b1;
                                trace_valid <= 1'b1;
                                trace_pc  <= insn_first ? pc_now : insn_pc;
                                trace_fn  <= dfn; trace_op <= op_now;
                                trace_wptr<= wptr;
                                ibyte <= ibyte + 2'd1;
                                if (areg == 32'h0) begin
                                    trace_a   <= areg; trace_b <= breg; trace_c <= creg;
                                    fetch_addr  <= tgt_now & 32'hFFFFFFFC;
                                    fetch_ibyte <= tgt_now[1:0];
                                    insn_first  <= 1'b1;
                                    state       <= S_FETCH;
                                end else begin
                                    areg <= breg; breg <= creg;    // pop
                                    trace_a   <= breg; trace_b <= creg; trace_c <= creg;
                                    insn_first <= 1'b1;
                                    if (ibyte == 2'd3) begin
                                        fetch_addr  <= ibase + 32'd4;
                                        fetch_ibyte <= 2'd0;
                                        state       <= S_FETCH;
                                    end
                                end
                            end

                            // ldl: push mem[Wptr + 4*op]
                            4'h7: begin
                                if (!ram_ok(a_local)) begin
                                    state <= S_ERROR;
                                end else begin
                                    rd_addr <= a_local;
                                    state   <= S_READ;
                                end
                            end

                            // ldnl: A := mem[A + 4*op]
                            4'h3: begin
                                if (!ram_ok(a_nonloc)) begin
                                    state <= S_ERROR;
                                end else begin
                                    rd_addr <= a_nonloc;
                                    state   <= S_READ;
                                end
                            end

                            // stl: mem[Wptr + 4*op] := A
                            4'hD: begin
                                if (!ram_ok(a_local)) begin
                                    state <= S_ERROR;
                                end else begin
                                    ram_wr    <= 1'b1;  wr_valid <= 1'b1;
                                    ram_waddr <= a_local; wr_addr <= a_local;
                                    ram_wdata <= areg;    wr_data <= areg;
                                    state     <= S_WRITE;
                                end
                            end

                            // stnl: mem[A + 4*op] := B
                            4'hE: begin
                                if (!ram_ok(a_nonloc)) begin
                                    state <= S_ERROR;
                                end else begin
                                    ram_wr    <= 1'b1;  wr_valid <= 1'b1;
                                    ram_waddr <= a_nonloc; wr_addr <= a_nonloc;
                                    ram_wdata <= breg;     wr_data <= breg;
                                    state     <= S_WRITE;
                                end
                            end

                            // call: push C,B,A,ret; Wptr -= 16; A := ret; jump
                            4'h9: begin
                                if (!ram_ok(wptr - 32'd4)) begin
                                    state <= S_ERROR;
                                end else begin
                                    ram_wr    <= 1'b1;  wr_valid <= 1'b1;
                                    ram_waddr <= wptr - 32'd4;  wr_addr <= wptr - 32'd4;
                                    ram_wdata <= creg;          wr_data <= creg;
                                    call_idx  <= 2'd0;
                                    state     <= S_CALLW;
                                end
                            end

                            // opr and anything else: not implemented in 2a
                            default: state <= S_ERROR;
                        endcase
                    end
                end

                // ------------------------------------------------------
                // ldl/ldnl read complete
                S_READ: begin
                    oreg <= 32'h0;
                    insn_first <= 1'b1;
                    trace_valid <= 1'b1;
                    trace_pc  <= insn_pc;
                    trace_fn  <= exe_fn;
                    trace_op  <= exe_op;
                    trace_wptr<= wptr;
                    ibyte <= ibyte + 2'd1;
                    if (exe_fn == 4'h7) begin                  // ldl: push
                        creg <= breg; breg <= areg; areg <= ram_rdata;
                        trace_a <= ram_rdata; trace_b <= areg; trace_c <= breg;
                    end else begin                             // ldnl: overwrite A
                        areg <= ram_rdata;
                        trace_a <= ram_rdata; trace_b <= breg; trace_c <= creg;
                    end
                    if (ibyte == 2'd3) begin
                        fetch_addr  <= ibase + 32'd4;
                        fetch_ibyte <= 2'd0;
                        state       <= S_FETCH;
                    end else begin
                        state <= S_DECODE;
                    end
                end

                // ------------------------------------------------------
                // stl/stnl write complete
                S_WRITE: begin
                    oreg <= 32'h0;
                    insn_first <= 1'b1;
                    trace_valid <= 1'b1;
                    trace_pc  <= insn_pc;
                    trace_fn  <= exe_fn;
                    trace_op  <= exe_op;
                    trace_wptr<= wptr;
                    ibyte <= ibyte + 2'd1;
                    if (exe_fn == 4'hD) begin                  // stl: pop
                        areg <= breg; breg <= creg;
                        trace_a <= breg; trace_b <= creg; trace_c <= creg;
                    end else begin                             // stnl: A := C
                        areg <= creg;
                        trace_a <= creg; trace_b <= breg; trace_c <= creg;
                    end
                    if (ibyte == 2'd3) begin
                        fetch_addr  <= ibase + 32'd4;
                        fetch_ibyte <= 2'd0;
                        state       <= S_FETCH;
                    end else begin
                        state <= S_DECODE;
                    end
                end

                // ------------------------------------------------------
                // call: four pushes, then jump
                S_CALLW: begin
                    if (call_idx == 2'd3) begin
                        wptr <= wptr - 32'd16;
                        areg <= exe_next;
                        oreg <= 32'h0;
                        insn_first <= 1'b1;
                        trace_valid <= 1'b1;
                        trace_pc  <= insn_pc;
                        trace_fn  <= exe_fn;
                        trace_op  <= exe_op;
                        trace_a   <= exe_next;
                        trace_b   <= breg; trace_c <= creg;
                        trace_wptr<= wptr - 32'd16;
                        fetch_addr  <= tgt_latch & 32'hFFFFFFFC;
                        fetch_ibyte <= tgt_latch[1:0];
                        insn_first  <= 1'b1;
                        state       <= S_FETCH;
                    end else begin
                        call_idx <= call_idx + 2'd1;
                        wr_valid <= 1'b1;
                        ram_wr   <= 1'b1;
                        case (call_idx)
                            2'd0: begin                        // push B @ Wptr-8
                                ram_waddr <= wptr - 32'd8;   wr_addr <= wptr - 32'd8;
                                ram_wdata <= breg;           wr_data <= breg;
                            end
                            2'd1: begin                        // push A @ Wptr-12
                                ram_waddr <= wptr - 32'd12;  wr_addr <= wptr - 32'd12;
                                ram_wdata <= areg;           wr_data <= areg;
                            end
                            default: begin                     // push ret @ Wptr-16
                                ram_waddr <= wptr - 32'd16;  wr_addr <= wptr - 32'd16;
                                ram_wdata <= exe_next;       wr_data <= exe_next;
                            end
                        endcase
                    end
                end

                // ------------------------------------------------------
                default: state <= S_ERROR;
            endcase
        end
    end

endmodule

`default_nettype wire
