`default_nettype none
module memory_reset_dut (
    input  wire        clk_i,
    input  wire        rst_i,  // synchronous control reset; RAM contents survive

    // sim-only image load port (harness / boot aid); highest priority.
    // 12-bit word index covers the default 4096-word array; t425_top
    // zero-extends its existing 10-bit load_widx_i port onto this.
    input  wire        load_en_i,
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [11:0] load_widx_i,   // wide for parameterised arrays; only INT_RAM_WORDS bits used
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
    // physical RAM port with the engine memif: the core is frozen during engine
    // activity (StEngPump / boot) so the two never assert in the same cycle;
    // the engine wins if they ever do. Read-only; same 1-cycle shape as the
    // routed CPU read (strobe in T, ready/rdata in T+1).
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] fetch_addr_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire        fetch_re_i,
    output wire        fetch_ready_o,
    output wire [31:0] fetch_rdata_o ,
    output wire bram_ready_o,
    output wire [31:0] bram_rdata_o,
    output wire ext_ready_o
);
mem_core #(.INT_RAM_WORDS(16)) core (
 .clk_i(clk_i),
 .rst_i(rst_i),
 .load_en_i(load_en_i),
 .load_widx_i(load_widx_i),
 .load_data_i(load_data_i),
 .cpu_ram_addr_i(cpu_ram_addr_i),
 .cpu_ram_re_i(cpu_ram_re_i),
 .cpu_ram_fre_i(cpu_ram_fre_i),
 .cpu_ram_we_i(cpu_ram_we_i),
 .cpu_ram_fwe_i(cpu_ram_fwe_i),
 .cpu_ram_be_i(cpu_ram_be_i),
 .cpu_ram_wdata_i(cpu_ram_wdata_i),
 .cpu_ram_ready_o(cpu_ram_ready_o),
 .cpu_ram_rdata_o(cpu_ram_rdata_o),
 .eng_mem_addr_i(eng_mem_addr_i),
 .eng_mem_req_i(eng_mem_req_i),
 .eng_mem_wr_i(eng_mem_wr_i),
 .eng_mem_wbe_i(eng_mem_wbe_i),
 .eng_mem_wdata_i(eng_mem_wdata_i),
 .eng_mem_ready_o(eng_mem_ready_o),
 .eng_mem_rdata_o(eng_mem_rdata_o),
 .fetch_addr_i(fetch_addr_i),
 .fetch_re_i(fetch_re_i),
 .fetch_ready_o(fetch_ready_o),
 .fetch_rdata_o(fetch_rdata_o)
);
mem_bram #(.INT_RAM_WORDS(16)) bram (
 .clk_i(clk_i), .rst_i(rst_i), .load_en_i(load_en_i),
 .load_widx_i(load_widx_i), .load_data_i(load_data_i),
 .mem_addr_i(cpu_ram_addr_i), .mem_req_i(cpu_ram_re_i | cpu_ram_we_i),
 .mem_wr_i(cpu_ram_we_i), .mem_wbe_i(cpu_ram_be_i),
 .mem_wdata_i(cpu_ram_wdata_i), .mem_ready_o(bram_ready_o),
 .mem_rdata_o(bram_rdata_o));
wire [31:0] unused_ext_data;
mem_ext ext (.clk_i(clk_i), .rst_i(rst_i),
 .mem_req_i(eng_mem_req_i), .mem_wr_i(eng_mem_wr_i),
 .mem_addr_i(eng_mem_addr_i), .mem_wbe_i(eng_mem_wbe_i),
 .mem_wdata_i(eng_mem_wdata_i), .mem_ready_o(ext_ready_o),
 .mem_rdata_o(unused_ext_data));
endmodule
`default_nettype wire
