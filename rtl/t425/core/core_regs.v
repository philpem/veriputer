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
//
// Address decode: word index = (addr[6:2] - 8), giving 20 words for
// #20..#6F. Callers only assert the ports for in-range addresses.
//
// The array is zero-initialised (like mem_bram) and retained across reset.
// Software initialises the timer-queue heads through ordinary CPU stores.
// If both ports write a byte on the same edge, the engine write wins.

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
    output wire [31:0] eng_rdata_o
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

    // Each stored byte has one explicit arbitration point. Distinct words
    // can still accept both ports on the same edge; only a colliding lane
    // gives the engine priority. Keep the exact20-word asynchronous bank.
    genvar word_index, byte_lane;
    generate
        for (word_index = 0; word_index < NWORD; word_index = word_index + 1) begin : g_word
            localparam [4:0] WordIndex = word_index[4:0];
            wire cpu_word = cpu_we_i && (cidx == WordIndex);
            wire eng_word = eng_we_i && (eidx == WordIndex);
            for (byte_lane = 0; byte_lane < 4; byte_lane = byte_lane + 1) begin : g_byte
                always @(posedge clk_i) begin
                    if (eng_word && eng_wbe_i[byte_lane])
                        r[word_index][8*byte_lane +: 8] <= eng_wdata_i[8*byte_lane +: 8];
                    else if (cpu_word && cpu_wbe_i[byte_lane])
                        r[word_index][8*byte_lane +: 8] <= cpu_wdata_i[8*byte_lane +: 8];
                end
            end
        end
    endgenerate

endmodule

`default_nettype wire
