// core_regs - reserved low-page core register bank (stage B1 of the
// memory-interface refactor; PLAN.md 4.1).
//
// The T425's reserved low page words #80000020..#8000006F are special
// registers, not user memory: Event (#20), TPtrLoc0/1 (#24/#28), the
// scheduler's *IntSave slots (#2C..#44) and the words above them. They
// MUST NOT appear on the CPU memory bus (memif), so they live here as a
// small register file reached through two single-cycle ports:
//
//   * CPU port     - the core FSM reads/writes the scheduler/timer words.
//                    Read is combinational from cpu_addr_i, write is
//                    synchronous; there is no ready handshake, so the
//                    memory sequencer is not disturbed.
//   * engine port  - the link engine's boot receiver peeks/pokes the bank
//                    (t425.pdf 3.6); combinational read, synchronous write.
//   * load port    - sim-only image initialiser for the reset-convention
//                    timer-queue heads; highest priority.
//
// Address decode: word index = (addr[6:2] - 8), giving 20 words for
// #20..#6F. Callers only assert the ports for in-range addresses.
//
// The array is zero-initialised (like mem_bram) rather than reset, so a
// pre-release load (with rst_i held) is not erased; this mirrors the
// golden model's zero-filled memory and mem_bram's initial block.

`default_nettype none

module core_regs (
    input  wire        clk_i,

    // CPU port (#20..#6F); combinational read, synchronous write
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] cpu_addr_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire        cpu_we_i,
    input  wire [3:0]  cpu_wbe_i,
    input  wire [31:0] cpu_wdata_i,
    output wire [31:0] cpu_rdata_o,

    // engine port (#20..#6F); combinational read, synchronous write
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] eng_addr_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire        eng_we_i,
    input  wire [3:0]  eng_wbe_i,
    input  wire [31:0] eng_wdata_i,
    output wire [31:0] eng_rdata_o,

    // sim-only image load (highest priority)
    input  wire        load_en_i,
    input  wire [4:0]  load_idx_i,
    input  wire [31:0] load_data_i
);

    localparam integer NWORD = 20;

    reg [31:0] r [0:NWORD-1];

    integer i;
    initial begin
        for (i = 0; i < NWORD; i = i + 1) r[i] = 32'h0;
    end

    wire [4:0] cidx = cpu_addr_i[6:2] - 5'd8;
    wire [4:0] eidx = eng_addr_i[6:2] - 5'd8;

    assign cpu_rdata_o = r[cidx];
    assign eng_rdata_o = r[eidx];

    always @(posedge clk_i) begin
        if (load_en_i) begin
            r[load_idx_i] <= load_data_i;
        end else begin
            if (cpu_we_i) begin
                if (cpu_wbe_i[0]) r[cidx][7:0]   <= cpu_wdata_i[7:0];
                if (cpu_wbe_i[1]) r[cidx][15:8]  <= cpu_wdata_i[15:8];
                if (cpu_wbe_i[2]) r[cidx][23:16] <= cpu_wdata_i[23:16];
                if (cpu_wbe_i[3]) r[cidx][31:24] <= cpu_wdata_i[31:24];
            end
            if (eng_we_i) begin
                if (eng_wbe_i[0]) r[eidx][7:0]   <= eng_wdata_i[7:0];
                if (eng_wbe_i[1]) r[eidx][15:8]  <= eng_wdata_i[15:8];
                if (eng_wbe_i[2]) r[eidx][23:16] <= eng_wdata_i[23:16];
                if (eng_wbe_i[3]) r[eidx][31:24] <= eng_wdata_i[31:24];
            end
        end
    end

endmodule

`default_nettype wire
