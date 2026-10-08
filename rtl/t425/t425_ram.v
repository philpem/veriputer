// t425_ram - 1K x 32-bit on-chip RAM (the T425's 4KB internal memory).
//
// Covers 0x80000000-0x80000FFF; the core guarantees addr[31:12] == 0x80000
// before issuing accesses, so only addr[11:2] is used as the word index.
//
// Read port is combinational for Phase 2a (sim-first; Phase 5 retimes this to
// an inferred sync-read BRAM for M4K/block-RAM mapping and adjusts the core
// FSM wait states). Writes are synchronous. The load port initialises the
// image (harness / future boot ROM); it takes priority over core writes.

module t425_ram (
    input  wire        clk_i,

    input  wire        load_en_i,
    input  wire [9:0]  load_widx_i,
    input  wire [31:0] load_data_i,

    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] raddr_i,           // word-indexed via [11:2]
    output wire [31:0] rdata_o,
    input  wire [31:0] waddr_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire        wr_en_i,
    input  wire [3:0]  wbe_i,             // byte write enables (4'hF = word)
    input  wire [31:0] wdata_i,

    // second (link-engine) master port (Phase 4b): transfers are invisible
    // to the CPU write-trace channel. Combinational read, sync byte write,
    // independent of the CPU port (colliding same-address writes are not
    // used by the design).
    // unused because the RAM is word-indexed (byte address bits [1:0] and
    // the upper address bits select nothing); intentional, not a bug.
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] e_raddr_i,
    output wire [31:0] e_rdata_o,
    input  wire        e_we_i,
    input  wire [31:0] e_waddr_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire [3:0]  e_wbe_i,
    input  wire [31:0] e_wdata_i
);

    // /*verilator public*/ exposes the array to the C++ testbench only (a
    // comment to synthesis tools) so the harness can dump final RAM for
    // program-level RTL-vs-golden diffs, including engine DMA writes.
    reg [31:0] mem [0:1023] /*verilator public*/;

    integer i;
    initial begin
        for (i = 0; i < 1024; i = i + 1) mem[i] = 32'h0;
    end

    always @(posedge clk_i) begin
        if (load_en_i) begin
            mem[load_widx_i] <= load_data_i;
        end else begin
            if (wr_en_i) begin
                if (wbe_i[0]) mem[waddr_i[11:2]][7:0]   <= wdata_i[7:0];
                if (wbe_i[1]) mem[waddr_i[11:2]][15:8]  <= wdata_i[15:8];
                if (wbe_i[2]) mem[waddr_i[11:2]][23:16] <= wdata_i[23:16];
                if (wbe_i[3]) mem[waddr_i[11:2]][31:24] <= wdata_i[31:24];
            end
            if (e_we_i) begin
                if (e_wbe_i[0]) mem[e_waddr_i[11:2]][7:0]   <= e_wdata_i[7:0];
                if (e_wbe_i[1]) mem[e_waddr_i[11:2]][15:8]  <= e_wdata_i[15:8];
                if (e_wbe_i[2]) mem[e_waddr_i[11:2]][23:16] <= e_wdata_i[23:16];
                if (e_wbe_i[3]) mem[e_waddr_i[11:2]][31:24] <= e_wdata_i[31:24];
            end
        end
    end

    assign rdata_o  = mem[raddr_i[11:2]];
    assign e_rdata_o = mem[e_raddr_i[11:2]];

endmodule
