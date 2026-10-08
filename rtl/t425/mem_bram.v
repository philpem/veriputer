// mem_bram - address-decoded 2-cycle synchronous block RAM backend for the
// T425 native memory interface (stage A of the memory-interface refactor;
// PLAN.md 4.1). Replaces t425_ram.v, whose falling-edge read workaround
// (FINDINGS F21) is gone: the CPU side is now a proper req/ready handshake.
//
// CPU (memif) side - single outstanding, no cancel:
//   cycle 1: mem_req_i high with mem_addr_i/mem_wr_i/mem_wbe_i/mem_wdata_i.
//            The read address is registered (or the write is applied).
//   cycle 2: mem_ready_o high; mem_rdata_o valid for a read.
//   The requester holds the payload stable while mem_req_i is high and
//   samples mem_rdata_i in the ready cycle. This is the Wishbone-Classic
//   "2-cycle req->ready" shape; a slower backend would simply delay ready
//   (wait states), which the core already tolerates (FINDINGS F21 rewrite).
//
// Engine side - the link engine's private second read/write port is kept
// for stage A (stage B unifies it onto the memif). Its read is combinational
// (zero latency) to match the engine's same-cycle consume; its write is
// synchronous. The engine never appears on the CPU write-trace channel.
//
// INT_RAM_WORDS is the number of 32-bit user-RAM words (default 1024 = 4KB,
// the T425's internal RAM; 0 = no user RAM). Byte write-enables and the
// sim-only image load port are preserved. The load port has the highest
// priority; CPU writes beat engine writes (as in t425_ram.v).

`default_nettype none

module mem_bram #(
    parameter integer INT_RAM_WORDS = 1024
)(
    input  wire        clk_i,

    // sim-only image load port (harness / boot aid); highest priority.
    // 12-bit word index: covers the default 4096-word array; t425_top
    // zero-extends its existing 10-bit load_widx_i port onto this.
    input  wire        load_en_i,
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [11:0] load_widx_i,   // wide for parameterised arrays; only INT_RAM_WORDS bits used
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire [31:0] load_data_i,

    // CPU native memory interface
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] mem_addr_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire        mem_req_i,
    input  wire        mem_wr_i,
    input  wire [3:0]  mem_wbe_i,
    input  wire [31:0] mem_wdata_i,
    output wire        mem_ready_o,
    output wire [31:0] mem_rdata_o,

    // engine private port (stage A; see header)
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] e_raddr_i,
    /* verilator lint_on UNUSEDSIGNAL */
    output wire [31:0] e_rdata_o,
    input  wire        e_we_i,
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] e_waddr_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire [3:0]  e_wbe_i,
    input  wire [31:0] e_wdata_i
);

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

    localparam integer DEPTH = (INT_RAM_WORDS <= 0) ? 1 : INT_RAM_WORDS;
    // word-index width and the top bit of the [IHI:2] word select
    localparam integer IDXW  = clog2(DEPTH);
    localparam integer IHI   = (IDXW < 2) ? 2 : (IDXW + 1);

    // /*verilator public*/ exposes the array to the C++ testbench only (a
    // comment to synthesis tools).
    reg [31:0] mem [0:DEPTH-1] /*verilator public*/;

    integer i;
    initial begin
        for (i = 0; i < DEPTH; i = i + 1) mem[i] = 32'h0;
    end

    // ------------------------------------------------------------------
    // CPU memif handshake. cpu_pend is the ready response: it is set the
    // cycle a request is first seen and cleared the following cycle, so the
    // requester sees exactly one ready pulse per req rising edge. Holding
    // req high is safe: a new transfer is latched once pending has fallen.
    reg        cpu_pend;
    reg [31:0] cpu_rdata;

    always @(posedge clk_i) begin
        if (load_en_i) begin
            // image load overrides any in-flight CPU/engine access
            cpu_pend <= 1'b0;
            /* verilator lint_off WIDTHTRUNC */
            mem[load_widx_i] <= load_data_i;
            /* verilator lint_on WIDTHTRUNC */
        end else begin
            if (mem_req_i && !cpu_pend) begin
                cpu_pend <= 1'b1;
                if (mem_wr_i) begin
                    if (mem_wbe_i[0]) mem[mem_addr_i[IHI:2]][7:0]   <= mem_wdata_i[7:0];
                    if (mem_wbe_i[1]) mem[mem_addr_i[IHI:2]][15:8]  <= mem_wdata_i[15:8];
                    if (mem_wbe_i[2]) mem[mem_addr_i[IHI:2]][23:16] <= mem_wdata_i[23:16];
                    if (mem_wbe_i[3]) mem[mem_addr_i[IHI:2]][31:24] <= mem_wdata_i[31:24];
                end else begin
                    cpu_rdata <= mem[mem_addr_i[IHI:2]];
                end
            end else if (cpu_pend) begin
                cpu_pend <= 1'b0;
            end

            // engine private write (transport-internal, off the CPU trace)
            if (e_we_i) begin
                if (e_wbe_i[0]) mem[e_waddr_i[IHI:2]][7:0]   <= e_wdata_i[7:0];
                if (e_wbe_i[1]) mem[e_waddr_i[IHI:2]][15:8]  <= e_wdata_i[15:8];
                if (e_wbe_i[2]) mem[e_waddr_i[IHI:2]][23:16] <= e_wdata_i[23:16];
                if (e_wbe_i[3]) mem[e_waddr_i[IHI:2]][31:24] <= e_wdata_i[31:24];
            end
        end
    end

    assign mem_ready_o = cpu_pend;
    assign mem_rdata_o = cpu_rdata;

    // engine private combinational read (zero latency, matches the engine's
    // same-cycle consume; see header). Replaced by a shared memif port in
    // stage B.
    assign e_rdata_o = mem[e_raddr_i[IHI:2]];

endmodule

`default_nettype wire
