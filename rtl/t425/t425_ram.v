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
    input  wire        clk,

    input  wire        load_en,
    input  wire [9:0]  load_widx,
    input  wire [31:0] load_data,

    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] raddr,             // word-indexed via [11:2]
    output wire [31:0] rdata,
    input  wire [31:0] waddr,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire        wr_en,
    input  wire [3:0]  wbe,               // byte write enables (4'hF = word)
    input  wire [31:0] wdata
);

    reg [31:0] mem [0:1023];

    integer i;
    initial begin
        for (i = 0; i < 1024; i = i + 1) mem[i] = 32'h0;
    end

    always @(posedge clk) begin
        if (load_en) begin
            mem[load_widx] <= load_data;
        end else if (wr_en) begin
            if (wbe[0]) mem[waddr[11:2]][7:0]   <= wdata[7:0];
            if (wbe[1]) mem[waddr[11:2]][15:8]  <= wdata[15:8];
            if (wbe[2]) mem[waddr[11:2]][23:16] <= wdata[23:16];
            if (wbe[3]) mem[waddr[11:2]][31:24] <= wdata[31:24];
        end
    end

    assign rdata = mem[raddr[11:2]];

endmodule
