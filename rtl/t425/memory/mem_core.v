// mem_core - dual-port internal user RAM for the T425 (F52, docs/design/
// internal-memory-path.md S0). Replaces mem_bram as the internal backend.
//
// Two independent ports over one 32-bit array:
//
//   Port A (coupled CPU port, cpu_ram_*): the core's own foreground fetch /
//     loads / stores. re/we are one-cycle strobes, be selects byte lanes,
//     rdata/ready come back. This is the port the fast path is built on.
//
//   Port B (engine memif, eng_mem_*): the link engine's DMA (boot load and
//     hard-channel in). Keeps the same 2-cycle req->ready shape as mem_bram
//     so the engine FSM, the boot receiver and the mem_ready_i-based cursor
//     advance are untouched. F54/S5 time-multiplexes this physical port with
//     the dedicated instruction-fetch read (fetch_*). Bounded engine pumping
//     lets the core execute while transport remains active. Engine requests
//     have priority; a simultaneous instruction fetch waits for port B.
//
// S0 extracted this as a timing-neutral refactor (port A reproduced
// mem_bram's 2-cycle handshake); S2 added the fast write strobe
// (cpu_ram_fwe_i), a fire-and-forget direct stl/stnl store fired in decode
// that touches no pending state so it cannot block the next port A access.
// The routed fwe/we split is the core's; reads and routed writes keep the
// 2-cycle shape.
//
// Arbitration (docs/design/internal-memory-path.md section 2): the ports are
// independent, so a foreground access never waits for the engine. The only
// hazard a true dual-port block RAM cannot resolve is a same-word access involving a write
// in one cycle on both ports; that is resolved in the CPU's favour with the
// engine's access held (never dropped): port B ready is withheld that cycle and
// the engine, which holds its payload until ready, retries. In practice the
// engine-pump protocol serialises the two masters, so this is a guard.
//
// The sim-only image load port (load_en_i) has the highest priority and keeps
// the RAM initial-only (zero-initialised, never reset), so a pre-release image
// survives rst_i, matching the golden loader.

`default_nettype none

module mem_core #(
    parameter integer INT_RAM_WORDS = 1024
)(
    input  wire        clk_i,
    input  wire        rst_i,  // synchronous control reset; RAM contents survive

    // sim-only image load port (harness / boot aid); highest priority.
    // Offset word index; retain at least 12 bits for legacy harnesses and
    // expand to cover every word in larger arrays. Out-of-depth loads are ignored.
    input  wire        load_en_i,
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [load_index_width(INT_RAM_WORDS, 12)-1:0] load_widx_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire [31:0] load_data_i,

    // Port A: coupled CPU port
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] cpu_ram_addr_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire        cpu_ram_re_i,     // routed read strobe (ready next cycle)
    input  wire        cpu_ram_fre_i,    // fast read strobe (S3/F52): latch the
                                         // word like re, but fire-and-forget -
                                         // it does NOT occupy the ready/pending
                                         // state, so port A is free the next
                                         // cycle for a prefetch or another fast
                                         // access (the direct ldl/ldnl issue
                                         // their read in decode).
    input  wire        cpu_ram_we_i,     // routed write strobe (ready next cycle)
    input  wire        cpu_ram_fwe_i,    // fast write strobe (fire-and-forget)
    input  wire [3:0]  cpu_ram_be_i,
    input  wire [31:0] cpu_ram_wdata_i,
    output wire        cpu_ram_ready_o,
    output wire [31:0] cpu_ram_rdata_o,

    // Port B: engine memif (2-cycle handshake, identical to mem_bram)
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] eng_mem_addr_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire        eng_mem_req_i,
    input  wire        eng_mem_wr_i,
    input  wire [3:0]  eng_mem_wbe_i,
    input  wire [31:0] eng_mem_wdata_i,
    output wire        eng_mem_ready_o,
    output wire [31:0] eng_mem_rdata_o,

    // Port B2: dedicated instruction-fetch read (F54/S5). Shares the second
    // physical RAM port with the engine memif. The core waits for an in-flight
    // DMA pass before executing; engine requests have priority if a background
    // fetch overlaps. Read-only; same 1-cycle shape as the
    // routed CPU read (strobe in T, ready/rdata in T+1).
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] fetch_addr_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire        fetch_re_i,
    output wire        fetch_ready_o,
    output wire [31:0] fetch_rdata_o
);

    // Keep the exclusive end address representable above MinInt. Valid
    // configurations remove this branch during elaboration/synthesis.
    generate
        if (INT_RAM_WORDS < 0 || INT_RAM_WORDS > 536870911) begin : g_invalid_ram_size
            invalid_int_ram_words_must_be_0_to_536870911 invalid_configuration();
        end
    endgenerate


    // Preserve legacy loader widths, expanding for larger non-power-of-two RAMs.
    function integer load_index_width;
        input integer words;
        input integer minimum;
        integer remainder;
        begin
            load_index_width = minimum;
            for (remainder = words - 1; remainder >= (1 << minimum);
                 remainder = remainder >> 1)
                load_index_width = load_index_width + 1;
        end
    endfunction


    // ceil(log2()) as a Verilog-2001 constant function (no $clog2).
    function integer clog2;
        input integer value;
        integer i;
        begin
            clog2 = 0;
            for (i = value - 1; i > 0; i = i >> 1)
                clog2 = clog2 + 1;
        end
    endfunction

    // The placeholder keeps invalid depths cheap to reject during elaboration.
    localparam integer DEPTH = (INT_RAM_WORDS <= 0 || INT_RAM_WORDS > 536870911)
                              ? 1 : INT_RAM_WORDS;
    // word-index width and the top bit of the [IHI:2] word select
    localparam integer IDXW  = clog2(DEPTH);
    localparam integer IHI   = (IDXW < 2) ? 2 : (IDXW + 1);

    // /*verilator public*/ exposes the array to the C++ testbench only (a
    // comment to synthesis tools).
    reg [31:0] mem [0:DEPTH-1] /*verilator public*/;

    wire [31:0] load_index = {{(32 - load_index_width(INT_RAM_WORDS, 12)){1'b0}},
                              load_widx_i};

    integer i;
    initial begin
        for (i = 0; i < DEPTH; i = i + 1) mem[i] = 32'h0;
    end

    // ------------------------------------------------------------------
    // Per-port pending-ready registers (the ready response, one cycle after a
    // request) and registered read data. Both ports share the single write
    // block below so the array has one driver.
    //
    // F54/S5: the second physical port (B) is time-multiplexed between the
    // engine memif and the dedicated instruction fetch. b_pend/b_rdata are
    // shared; b_is_eng records which master owns the in-flight transfer so the
    // ready line is routed back to the right one. The two masters are mutually
    // exclusive in practice (the core freezes during engine activity); the
    // engine has priority if a fetch request is ever asserted alongside it.
    reg        a_pend;
    reg [31:0] a_rdata;
    reg        b_pend, b_is_eng;
    reg [31:0] b_rdata;

    wire        a_req = cpu_ram_re_i | cpu_ram_we_i;
    wire        a_wr  = cpu_ram_we_i | cpu_ram_fwe_i;  // port-A write (routed or fast)
    wire        a_act = a_req | cpu_ram_fwe_i | cpu_ram_fre_i;
    wire [IHI:2] a_word = cpu_ram_addr_i[IHI:2];
    wire [IHI:2] b_word = eng_mem_addr_i[IHI:2];
    wire [IHI:2] f_word = fetch_addr_i[IHI:2];
    // engine request/ownership; the engine holds its req high until ready, so
    // b_eng_holds stays true through the pending cycle.
    wire        b_eng_req   = eng_mem_req_i & ~b_pend;
    wire        b_eng_holds = b_eng_req | (b_pend & b_is_eng);
    // fetch request: only accepted when the engine does not own port B.
    wire        b_fetch_req = fetch_re_i & ~b_pend & ~b_eng_holds;
    // Mixed-port same-word accesses involving a write are undefined in BRAM.
    // Port A wins; engine holds its payload and fetch must retry when not ready.
    wire        col = a_act & b_eng_req & (a_word == b_word) &
                      (cpu_ram_we_i | cpu_ram_fwe_i | eng_mem_wr_i);
    // port-B access decode: engine has priority over fetch, but port A wins
    // a same-word collision;
    // otherwise the fetch may access. Exactly one read OR one write statement
    // below, so the second physical port keeps the canonical synchronous
    // block-RAM idiom (one write + one registered read per port).
    wire        b_acc_eng  = b_eng_req & ~col;
    wire        f_col = a_wr & b_fetch_req & (a_word == f_word);
    wire        b_acc_fet  = b_fetch_req & ~b_acc_eng & ~f_col;
    wire        b_acc      = b_acc_eng | b_acc_fet;
    wire        b_acc_wr   = b_acc_eng & eng_mem_wr_i;
    wire [IHI:2] b_acc_word = b_acc_eng ? b_word : f_word;

    always @(posedge clk_i) begin
        if (load_en_i) begin
            // image load overrides any in-flight access
            a_pend  <= 1'b0;
            b_pend  <= 1'b0;
            b_is_eng <= 1'b0;
            /* verilator lint_off WIDTHTRUNC */
            if (INT_RAM_WORDS > 0 && load_index < INT_RAM_WORDS)
                mem[load_widx_i] <= load_data_i;
            /* verilator lint_on WIDTHTRUNC */
        end else if (rst_i) begin
            a_pend <= 1'b0;
            b_pend <= 1'b0;
            b_is_eng <= 1'b0;
        end else begin
            // ---- port B (engine memif OR instruction fetch; engine wins): the
            // write is applied / the word latched on the request cycle, ready
            // the following cycle. The engine's write is held (not dropped) on a
            // mixed-port same-word collision.
            if (b_acc_wr) begin
                if (eng_mem_wbe_i[0]) mem[b_acc_word][7:0]   <= eng_mem_wdata_i[7:0];
                if (eng_mem_wbe_i[1]) mem[b_acc_word][15:8]  <= eng_mem_wdata_i[15:8];
                if (eng_mem_wbe_i[2]) mem[b_acc_word][23:16] <= eng_mem_wdata_i[23:16];
                if (eng_mem_wbe_i[3]) mem[b_acc_word][31:24] <= eng_mem_wdata_i[31:24];
                b_pend   <= 1'b1;
                b_is_eng <= 1'b1;
            end else if (b_acc) begin
                b_rdata  <= mem[b_acc_word];
                b_pend   <= 1'b1;
                b_is_eng <= b_acc_eng;
            end else if (b_pend) begin
                b_pend   <= 1'b0;
                b_is_eng <= 1'b0;
            end

            // ---- port A (coupled CPU port). One write statement and one
            // registered read only - the canonical block-RAM idiom (mem_bram
            // uses the same), so the array infers Block RAM and not LUT RAM.
            // A routed read/write is a request cycle (ready / read data the
            // following cycle), matching the sequencer's req->ready shape. The
            // fast direct store (fwe) is fire-and-forget: it uses the same
            // single write statement and touches no pending state, so it
            // cannot block the next port A access. The fast direct load
            // (fre, S3) shares the one registered read; it also touches no
            // pending state, so the very next cycle's port A request (a
            // prefetch or another fast access) is accepted normally.
            if (a_wr) begin
                if (cpu_ram_be_i[0]) mem[a_word][7:0]   <= cpu_ram_wdata_i[7:0];
                if (cpu_ram_be_i[1]) mem[a_word][15:8]  <= cpu_ram_wdata_i[15:8];
                if (cpu_ram_be_i[2]) mem[a_word][23:16] <= cpu_ram_wdata_i[23:16];
                if (cpu_ram_be_i[3]) mem[a_word][31:24] <= cpu_ram_wdata_i[31:24];
            end else if (cpu_ram_fre_i || (cpu_ram_re_i && !a_pend)) begin
                a_rdata <= mem[a_word];
            end
            // only the routed paths (re/we) occupy the port for a cycle;
            // the fire-and-forget store never sets pending.
            if (a_req && !a_pend) begin
                a_pend <= 1'b1;
            end else if (a_pend) begin
                a_pend <= 1'b0;
            end
        end
    end

    assign cpu_ram_ready_o = a_pend;
    assign cpu_ram_rdata_o = a_rdata;
    assign eng_mem_ready_o = b_pend & b_is_eng;
    assign eng_mem_rdata_o = b_rdata;
    assign fetch_ready_o   = b_pend & ~b_is_eng;
    assign fetch_rdata_o   = b_rdata;

endmodule

`default_nettype wire
