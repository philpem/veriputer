// mem_arb - CPU/engine memory-bus arbiter for the T425 native memory
// interface (stage B2; docs/architecture.md).
//
// One backend port (the address-decoded mem_bram / mem_ext pair behind it)
// is shared by two masters: the CPU (whose request already includes the
// instruction prefetch) and the link engine. docs/architecture.md requires the CPU to
// have higher priority than link-engine DMA - the T425-20A contention
// measurements in *The Parallel Protocol Engine* show concurrent link
// activity costs the processor no more than ~10%, i.e. the engine never
// stalls the CPU. CPU DMA can therefore reach any memory (internal Fast RAM
// or external) through the same port.
//
// Arbitration rules:
//   * CPU wins whenever it requests, and on ties (cpu_req_i is checked first).
//   * Otherwise the engine is granted.
//   * A grant is held until the backend asserts ready: one transfer is
//     outstanding at a time and a new master can never steal the bus
//     mid-transfer (which would corrupt the in-flight address/data).
// The backend keeps the same 2-cycle req->ready shape as mem_bram/mem_ext;
// the arbiter just routes the selected master's request onto it.
//
// eng_wr_o/eng_waddr_o/eng_wbe_o/eng_wdata_o are a sim-observation side band
// for the testbench's software RAM mirror: the engine's write is applied by
// the backend on the request cycle, so the mirror can track it without ever
// emitting a CPU write-trace record.

`default_nettype none

module mem_arb (
    input  wire        clk_i,
    input  wire        rst_i,

    // CPU master
    input  wire        cpu_req_i,
    input  wire [31:0] cpu_addr_i,
    input  wire        cpu_wr_i,
    input  wire [3:0]  cpu_wbe_i,
    input  wire [31:0] cpu_wdata_i,
    output wire        cpu_ready_o,
    output wire [31:0] cpu_rdata_o,

    // engine master
    input  wire        eng_req_i,
    input  wire [31:0] eng_addr_i,
    input  wire        eng_wr_i,
    input  wire [3:0]  eng_wbe_i,
    input  wire [31:0] eng_wdata_i,
    output wire        eng_ready_o,
    output wire [31:0] eng_rdata_o,

    // engine write observation for the testbench mirror (see header)
    output wire        eng_wr_o,
    output wire [31:0] eng_waddr_o,
    output wire [3:0]  eng_wbe_o,
    output wire [31:0] eng_wdata_o,

    // unified backend
    output wire        mem_req_o,
    output wire [31:0] mem_addr_o,
    output wire        mem_wr_o,
    output wire [3:0]  mem_wbe_o,
    output wire [31:0] mem_wdata_o,
    input  wire        mem_ready_i,
    input  wire [31:0] mem_rdata_i
);

    // sel: which master owns the bus while granted (0 = CPU, 1 = engine).
    // granted: a transfer has been issued and is awaiting ready.
    reg sel;
    reg granted;

    // combinational winner this cycle when the bus is free; CPU wins ties
    wire eng_wins = ~cpu_req_i & eng_req_i;

    always @(posedge clk_i) begin
        if (rst_i) begin
            sel     <= 1'b0;
            granted <= 1'b0;
        end else if (!granted) begin
            if (cpu_req_i) begin
                granted <= 1'b1;
                sel     <= 1'b0;
            end else if (eng_req_i) begin
                granted <= 1'b1;
                sel     <= 1'b1;
            end
        end else if (mem_ready_i) begin
            granted <= 1'b0;
        end
    end

    // the owner of the current transfer: latched while granted, else the
    // combinational winner on the request cycle
    wire owner_eng = granted ? (sel == 1'b1) : eng_wins;

    assign mem_req_o   = granted | cpu_req_i | eng_req_i;
    assign mem_addr_o  = owner_eng ? eng_addr_i  : cpu_addr_i;
    assign mem_wr_o    = owner_eng ? eng_wr_i    : cpu_wr_i;
    assign mem_wbe_o   = owner_eng ? eng_wbe_i   : cpu_wbe_i;
    assign mem_wdata_o = owner_eng ? eng_wdata_i : cpu_wdata_i;

    // Response ownership is latched: the request-cycle winner only drives
    // the backend payload. A backend response cannot acknowledge a fresh
    // ungranted request or feed request arbitration back into CPU progress.
    assign cpu_ready_o = granted & ~sel & mem_ready_i;
    assign cpu_rdata_o = mem_rdata_i;
    assign eng_ready_o = granted & sel & mem_ready_i;
    assign eng_rdata_o = mem_rdata_i;

    // engine write observation: valid from the request cycle through the
    // ready cycle (the payload is held stable across both, so re-sampling is
    // idempotent for the mirror).
    assign eng_wr_o    = owner_eng & eng_wr_i;
    assign eng_waddr_o = eng_addr_i;
    assign eng_wbe_o   = eng_wbe_i;
    assign eng_wdata_o = eng_wdata_i;

endmodule

`default_nettype wire
