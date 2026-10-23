// mem_core - dual-port internal user RAM for the T425 (F52, docs/design/
// internal-memory-path.md S0). Replaces mem_bram as the internal backend.
//
// Two independent ports over word-wide storage (Xilinx/generic tools) or
// four byte-wide storage banks (Quartus):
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
// Reset cancels pending control responses. RAM is zero-initialised once,
// never reset; data written through either functional port survives rst_i.

`default_nettype none

// Quartus 13 recognises the byte-bank template, while ISE packs a shared
// word array with byte enables into one RAMB36 for the default 4 KB depth.
// T425_RAM_BYTE_BANKS forces the existing bank form for Vivado comparisons.
// Keep the internal selection local to this source, including peek_word.
`ifdef ALTERA_RESERVED_QIS
`define T425_MEM_CORE_BYTE_BANKS
`elsif T425_RAM_BYTE_BANKS
`define T425_MEM_CORE_BYTE_BANKS
`endif

module mem_core #(
    parameter integer INT_RAM_WORDS = 1024
)(
    input  wire        clk_i,
    input  wire        rst_i,  // synchronous control reset; RAM contents survive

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

    // ------------------------------------------------------------------
    // Per-port pending-ready registers (the ready response, one cycle after a
    // request). Storage and read-data holding are kept separate so each
    // inferred RAM has the canonical WRITE_FIRST true-dual-port template.
    //
    // F54/S5: the second physical port (B) is time-multiplexed between the
    // engine memif and the dedicated instruction fetch. b_pend/b_rdata are
    // shared; b_is_eng records which master owns the in-flight transfer so the
    // ready line is routed back to the right one. The two masters are mutually
    // exclusive in practice (the core freezes during engine activity); the
    // engine has priority if a fetch request is ever asserted alongside it.
    reg        a_pend;
    wire [31:0] a_rdata;
    reg        b_pend, b_is_eng;
    wire [31:0] b_rdata;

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
    // otherwise the fetch may access. Each accepted request is one logical
    // read or write; the storage template and output holding below
    // preserve that interface independently of the RAM's WRITE_FIRST mode.
    wire        b_acc_eng  = b_eng_req & ~col;
    wire        f_col = a_wr & b_fetch_req & (a_word == f_word);
    wire        b_acc_fet  = b_fetch_req & ~b_acc_eng & ~f_col;
    wire        b_acc      = b_acc_eng | b_acc_fet;
    wire        b_acc_wr   = b_acc_eng & eng_mem_wr_i;
    wire [IHI:2] b_acc_word = b_acc_eng ? b_word : f_word;

    wire a_read = ~a_wr & (cpu_ram_fre_i | (cpu_ram_re_i & ~a_pend));
    wire b_read = b_acc & ~b_acc_wr;
    wire [31:0] a_raw, b_raw;

    // The RAM's own outputs are WRITE_FIRST and update on every edge. Only
    // an accepted logical read exposes that fresh result. On the next edge,
    // capture it before the raw output may change, preserving the last-read
    // value during idle, writes (including byte-enable zero), and reset.
    // Held data is not reset. The read-select flags clear on reset, while
    // their prior values still capture the last accepted raw result into the
    // held registers on that edge, preserving valid pre-reset read data.
    reg a_read_q, b_read_q;
    reg [31:0] a_hold, b_hold;
    always @(posedge clk_i) begin
        a_read_q <= ~rst_i & a_read;
        b_read_q <= ~rst_i & b_read;
        if (a_read_q) a_hold <= a_raw;
        if (b_read_q) b_hold <= b_raw;
    end
    assign a_rdata = a_read_q ? a_raw : a_hold;
    assign b_rdata = b_read_q ? b_raw : b_hold;

`ifdef T425_MEM_CORE_BYTE_BANKS
    genvar lane;
    generate
        for (lane = 0; lane < 4; lane = lane + 1) begin : g_byte
            mem_tdp_byte #(.DEPTH(DEPTH), .ADDR_WIDTH(IHI-1)) storage (
                .clk_i(clk_i),
                .a_addr_i(a_word),
                .a_we_i(~rst_i & a_wr & cpu_ram_be_i[lane]),
                .a_wdata_i(cpu_ram_wdata_i[lane*8 +: 8]),
                .a_rdata_o(a_raw[lane*8 +: 8]),
                .b_addr_i(b_acc_word),
                .b_we_i(~rst_i & b_acc_wr & eng_mem_wbe_i[lane]),
                .b_wdata_i(eng_mem_wdata_i[lane*8 +: 8]),
                .b_rdata_o(b_raw[lane*8 +: 8])
            );
        end
    endgenerate
`else
    // One shared array lets Xilinx combine the four byte enables in a
    // word-wide block RAM. Preserve the byte-bank WRITE_FIRST raw results;
    // accepted-read selection and last-read holding above are unchanged.
    reg [31:0] mem [0:DEPTH-1] /*verilator public*/;
    reg [31:0] a_word_raw, b_word_raw;
    wire [3:0] a_byte_we = {4{~rst_i & a_wr}} & cpu_ram_be_i;
    wire [3:0] b_byte_we = {4{~rst_i & b_acc_wr}} & eng_mem_wbe_i;
    assign a_raw = a_word_raw;
    assign b_raw = b_word_raw;

    integer init_word;
    initial begin
        for (init_word = 0; init_word < DEPTH; init_word = init_word + 1)
            mem[init_word] = 32'h00000000;
    end

    integer a_lane, b_lane;
    always @(posedge clk_i) begin
        for (a_lane = 0; a_lane < 4; a_lane = a_lane + 1) begin
            if (a_byte_we[a_lane]) begin
                mem[a_word][a_lane*8 +: 8] <= cpu_ram_wdata_i[a_lane*8 +: 8];
                a_word_raw[a_lane*8 +: 8] <= cpu_ram_wdata_i[a_lane*8 +: 8];
            end else begin
                a_word_raw[a_lane*8 +: 8] <= mem[a_word][a_lane*8 +: 8];
            end
        end
    end

    always @(posedge clk_i) begin
        for (b_lane = 0; b_lane < 4; b_lane = b_lane + 1) begin
            if (b_byte_we[b_lane]) begin
                mem[b_acc_word][b_lane*8 +: 8] <= eng_mem_wdata_i[b_lane*8 +: 8];
                b_word_raw[b_lane*8 +: 8] <= eng_mem_wdata_i[b_lane*8 +: 8];
            end else begin
                b_word_raw[b_lane*8 +: 8] <= mem[b_acc_word][b_lane*8 +: 8];
            end
        end
    end
`endif

    // Read actual storage on demand without copying the whole array on every
    // simulated edge. This simulator-only observer cannot load memory and adds
    // no hardware read port. Quartus 13 does not predefine SYNTHESIS.
`ifdef VERILATOR
    function [31:0] peek_word;
        /*verilator public*/
        input integer index;
        begin
`ifdef T425_MEM_CORE_BYTE_BANKS
            peek_word = {g_byte[3].storage.mem[index],
                         g_byte[2].storage.mem[index],
                         g_byte[1].storage.mem[index],
                         g_byte[0].storage.mem[index]};
`else
            peek_word = mem[index];
`endif
        end
    endfunction
`endif

    always @(posedge clk_i) begin
        if (rst_i) begin
            a_pend <= 1'b0;
            b_pend <= 1'b0;
            b_is_eng <= 1'b0;
        end else begin
            if (b_acc_wr) begin
                b_pend <= 1'b1;
                b_is_eng <= 1'b1;
            end else if (b_acc) begin
                b_pend <= 1'b1;
                b_is_eng <= b_acc_eng;
            end else if (b_pend) begin
                b_pend <= 1'b0;
                b_is_eng <= 1'b0;
            end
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

`ifdef T425_MEM_CORE_BYTE_BANKS
`undef T425_MEM_CORE_BYTE_BANKS
`endif

`default_nettype wire
