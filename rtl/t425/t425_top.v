// t425_top - core + on-chip RAM + link engine + trace/write channels.
//
// The commit-trace and write-channel ports are the harness contract shared
// with the Phase 1 stub (see PLAN.md). External memory interface lands in
// Phase 2c; the Phase 4b link engine is instantiated here so its parallel
// byte lanes are the top-level transport contract.

`default_nettype none

module t425_top #(
    parameter ENTRY_WPTR = 32'h8000_1000
)(
    input  wire        clk_i,
    input  wire        rst_i,   // synchronous, active-high (see header note)
    input  wire [31:0] boot_iptr_i,
    input  wire        boot_en_i,   // link-boot mode (Phase 4d)

    // memory image load (sim harness / boot aid; superseded by link boot)
    input  wire        load_en_i,
    input  wire [9:0]  load_widx_i,
    input  wire [31:0] load_data_i,

    // instruction-commit trace
    output wire        trace_valid_o,
    output wire [31:0] trace_pc_o,
    output wire [3:0]  trace_fn_o,
    output wire [31:0] trace_op_o,
    output wire [31:0] trace_a_o,
    output wire [31:0] trace_b_o,
    output wire [31:0] trace_c_o,
    output wire [31:0] trace_wptr_o,

    // write channel
    output wire        wr_valid_o,
    output wire [31:0] wr_addr_o,
    output wire [31:0] wr_data_o,
    output wire [3:0]  wr_be_o,          // 4'hF = word; else one byte lane

    // Engine (boot receiver / hard-channel DMA) RAM write port, brought out
    // for the testbench's software RAM mirror only. These bytes never appear
    // on the CPU write channel, but the mirror must still track them so a
    // later CPU write's "old value" is right. Sim-observation only; no logic
    // on the synthesizable path depends on them.
    output wire        e_we_o,
    output wire [31:0] e_waddr_o,
    output wire [3:0]  e_wbe_o,
    output wire [31:0] e_wdata_o,

    output wire        error_o,
    output wire        halted_o,          // scheduler idle (no runnable process)
    output wire        boot_done_o,       // link count-load complete (Phase 4d)

    // parallel link lanes: 4 links x (out data/valid/ack, in data/valid/ack)
    // (flat ports by design - see PLAN.md section 2 link-model decision)
    output wire [7:0]  link0_out_d_o,
    output wire        link0_out_valid_o,
    input  wire        link0_out_ack_i,
    input  wire [7:0]  link0_in_d_i,
    input  wire        link0_in_valid_i,
    output wire        link0_in_ack_o,
    output wire [7:0]  link1_out_d_o,
    output wire        link1_out_valid_o,
    input  wire        link1_out_ack_i,
    input  wire [7:0]  link1_in_d_i,
    input  wire        link1_in_valid_i,
    output wire        link1_in_ack_o,
    output wire [7:0]  link2_out_d_o,
    output wire        link2_out_valid_o,
    input  wire        link2_out_ack_i,
    input  wire [7:0]  link2_in_d_i,
    input  wire        link2_in_valid_i,
    output wire        link2_in_ack_o,
    output wire [7:0]  link3_out_d_o,
    output wire        link3_out_valid_o,
    input  wire        link3_out_ack_i,
    input  wire [7:0]  link3_in_d_i,
    input  wire        link3_in_valid_i,
    output wire        link3_in_ack_o
);

    wire [31:0] ram_raddr, ram_rdata, ram_waddr, ram_wdata;
    wire        ram_wr;
    wire [3:0]  ram_wbe;

    // engine second RAM master port
    wire [31:0] eng_raddr, eng_rdata, eng_waddr, eng_wdata;
    wire        eng_we;
    wire [3:0]  eng_wbe;

    // core <-> engine token/event interface
    wire        eng_cmd_valid, eng_cmd_done, eng_step;
    wire [2:0]  eng_cmd_hc, eng_cmd_op, eng_cmd_reply;
    wire [31:0] eng_cmd_pri, eng_cmd_ptr, eng_cmd_cnt;
    wire        eng_pump_active, eng_busy;
    wire        eng_pend0_valid, eng_pend1_valid;
    wire [2:0]  eng_pend0_hc, eng_pend0_tok, eng_pend1_hc, eng_pend1_tok;

    // boot-from-link handshake: the engine releases the CPU hold when the
    // count-load completes and supplies the workspace descriptor it computed
    wire        eng_boot_done;
    wire [31:0] eng_boot_wptr;
    wire [31:0] eng_boot_iptr;
    wire [1:0]  eng_boot_link;
    // The boot process's C register is the bootstrapping link's input-channel
    // word: 0x80000000 + 4*(4 + link) = 0x80000010 + 4*link (FINDINGS F12;
    // Link0In = 0x80000010). A = B = 0.
    wire [31:0] eng_boot_c = 32'h80000010 + {28'b0, eng_boot_link, 2'b00};
    wire        core_boot_hold = boot_en_i & ~eng_boot_done;
    assign boot_done_o = eng_boot_done;

    // Single source of truth for the boot load/entry address (FINDINGS F17):
    // in link-boot mode the receiver's MemStart parameter drives the core's
    // fetch base as well, so the engine cannot load to one address while the
    // core starts at another. The non-boot path keeps the boot_iptr_i input
    // unchanged.
    wire [31:0] core_boot_iptr = boot_en_i ? eng_boot_iptr : boot_iptr_i;

    // Engine RAM write port observation for the testbench mirror (M5).
    assign e_we_o    = eng_we;
    assign e_waddr_o = eng_waddr;
    assign e_wbe_o   = eng_wbe;
    assign e_wdata_o = eng_wdata;

    t425_core #(
        .ENTRY_WPTR (ENTRY_WPTR)
    ) core (
        .clk_i      (clk_i),
        .rst_i      (rst_i),
        .boot_iptr_i (core_boot_iptr),
        .boot_hold_i (core_boot_hold),
        .boot_wptr_i (eng_boot_wptr),
        .boot_c_i    (eng_boot_c),
        .ram_raddr_o(ram_raddr),
        .ram_rdata_i(ram_rdata),
        .ram_wr_o   (ram_wr),
        .ram_waddr_o(ram_waddr),
        .ram_wbe_o  (ram_wbe),
        .ram_wdata_o(ram_wdata),
        .trace_valid_o(trace_valid_o),
        .trace_pc_o (trace_pc_o),
        .trace_fn_o (trace_fn_o),
        .trace_op_o (trace_op_o),
        .trace_a_o  (trace_a_o),
        .trace_b_o  (trace_b_o),
        .trace_c_o  (trace_c_o),
        .trace_wptr_o(trace_wptr_o),
        .wr_valid_o (wr_valid_o),
        .wr_addr_o  (wr_addr_o),
        .wr_data_o  (wr_data_o),
        .wr_be_o    (wr_be_o),
        .error_o    (error_o),
        .halted_o   (halted_o),
        .eng_cmd_valid_o(eng_cmd_valid),
        .eng_cmd_hc_o   (eng_cmd_hc),
        .eng_cmd_op_o   (eng_cmd_op),
        .eng_cmd_pri_o  (eng_cmd_pri),
        .eng_cmd_ptr_o  (eng_cmd_ptr),
        .eng_cmd_cnt_o  (eng_cmd_cnt),
        .eng_cmd_done_i (eng_cmd_done),
        .eng_cmd_reply_i(eng_cmd_reply),
        .eng_step_o     (eng_step),
        .eng_pump_active_i(eng_pump_active),
        .eng_busy_i     (eng_busy),
        .eng_pend0_valid_i(eng_pend0_valid),
        .eng_pend0_hc_i (eng_pend0_hc),
        .eng_pend0_tok_i(eng_pend0_tok),
        .eng_pend1_valid_i(eng_pend1_valid),
        .eng_pend1_hc_i (eng_pend1_hc),
        .eng_pend1_tok_i(eng_pend1_tok)
    );

    link_engine engine (
        .clk_i      (clk_i),
        .rst_i      (rst_i),
        .cmd_valid_i(eng_cmd_valid),
        .cmd_hc_i   (eng_cmd_hc),
        .cmd_op_i   (eng_cmd_op),
        .cmd_pri_i  (eng_cmd_pri),
        .cmd_ptr_i  (eng_cmd_ptr),
        .cmd_cnt_i  (eng_cmd_cnt),
        .cmd_done_o (eng_cmd_done),
        .cmd_reply_o(eng_cmd_reply),
        .step_i     (eng_step),
        .active_o   (eng_pump_active),
        .busy_o     (eng_busy),
        .boot_en_i  (boot_en_i),
        .boot_done_o(eng_boot_done),
        .boot_wptr_o(eng_boot_wptr),
        .boot_iptr_o(eng_boot_iptr),
        .boot_link_o(eng_boot_link),
        .pend0_valid_o(eng_pend0_valid),
        .pend0_hc_o (eng_pend0_hc),
        .pend0_tok_o(eng_pend0_tok),
        .pend1_valid_o(eng_pend1_valid),
        .pend1_hc_o (eng_pend1_hc),
        .pend1_tok_o(eng_pend1_tok),
        .e_raddr_o  (eng_raddr),
        .e_rdata_i  (eng_rdata),
        .e_we_o     (eng_we),
        .e_waddr_o  (eng_waddr),
        .e_wbe_o    (eng_wbe),
        .e_wdata_o  (eng_wdata),
        .link0_out_d_o(link0_out_d_o),
        .link0_out_valid_o(link0_out_valid_o),
        .link0_out_ack_i(link0_out_ack_i),
        .link0_in_d_i(link0_in_d_i),
        .link0_in_valid_i(link0_in_valid_i),
        .link0_in_ack_o(link0_in_ack_o),
        .link1_out_d_o(link1_out_d_o),
        .link1_out_valid_o(link1_out_valid_o),
        .link1_out_ack_i(link1_out_ack_i),
        .link1_in_d_i(link1_in_d_i),
        .link1_in_valid_i(link1_in_valid_i),
        .link1_in_ack_o(link1_in_ack_o),
        .link2_out_d_o(link2_out_d_o),
        .link2_out_valid_o(link2_out_valid_o),
        .link2_out_ack_i(link2_out_ack_i),
        .link2_in_d_i(link2_in_d_i),
        .link2_in_valid_i(link2_in_valid_i),
        .link2_in_ack_o(link2_in_ack_o),
        .link3_out_d_o(link3_out_d_o),
        .link3_out_valid_o(link3_out_valid_o),
        .link3_out_ack_i(link3_out_ack_i),
        .link3_in_d_i(link3_in_d_i),
        .link3_in_valid_i(link3_in_valid_i),
        .link3_in_ack_o(link3_in_ack_o)
    );

    t425_ram ram (
        .clk_i      (clk_i),
        .load_en_i  (load_en_i),
        .load_widx_i(load_widx_i),
        .load_data_i(load_data_i),
        .raddr_i    (ram_raddr),
        .rdata_o    (ram_rdata),
        .wr_en_i    (ram_wr),
        .waddr_i    (ram_waddr),
        .wbe_i      (ram_wbe),
        .wdata_i    (ram_wdata),
        .e_raddr_i  (eng_raddr),
        .e_rdata_o  (eng_rdata),
        .e_we_i     (eng_we),
        .e_waddr_i  (eng_waddr),
        .e_wbe_i    (eng_wbe),
        .e_wdata_i  (eng_wdata)
    );

endmodule

`default_nettype wire
