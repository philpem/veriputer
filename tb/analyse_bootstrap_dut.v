`default_nettype none
// Observation-only wrapper; no production interface changes.
module analyse_bootstrap_dut(
    input  wire        clk_i,
    input  wire        rst_i,   // synchronous, active-high (see header note)
    // Phase 7 timer tick: used only when SELF_TICK == 0 (see above).
    input  wire        tick_i,
    // core quantum pulse (combinational, one cycle): the four timer-clock
    // advance events (commit, per-byte move/2D step, running idle). Exposed
    // so a SoC can observe the core's quantum schedule.
    output wire        tmr_step_o,
    // Phase 7 timer clocks (raw clk0_r/clk1_r of the core), exposed for SoC
    // observation and rate checks.
    output wire [31:0] timer_hi_o,
    output wire [31:0] timer_lo_o,
    // Phase 7 service pins: Analyse (halt at the next descheduling point) and
    // ErrorIn (ORed into the Error pin only).
    input  wire        analyse_i,
    input  wire        errorin_i,
    // Phase 7c hardware event channel (t425.pdf section 6)
    input  wire        eventreq_i,
    output wire        eventack_o,
    output wire        eventwaiting_o,
    input  wire [31:0] boot_iptr_i,
    input  wire        boot_en_i,   // link-boot mode (Phase 4d)
    input  wire        bootfromrom_i, // BootFromROM entry select (Phase 7b)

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
    output wire        errorpin_o,        // datasheet Error pin: ErrorFlag | ErrorIn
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
    output wire        link3_in_ack_o,
    output wire [31:0] debug_a_o, debug_b_o, debug_w_o, debug_i_o, debug_status_o,
    output wire debug_j0_o, debug_alarm0_o, debug_alarm1_o, debug_fetch_o,
    output wire debug_dma_ready_o, debug_dma_read_o,
    output wire [6:0] debug_state_o,
    output wire [31:0] debug_head0_o, debug_head1_o
);
 t425_top dut(
 .memory_init_hold_i(1'b0),
 .clk_i(clk_i),
 .rst_i(rst_i),
 .tick_i(tick_i),
 .tmr_step_o(tmr_step_o),
 .timer_hi_o(timer_hi_o),
 .timer_lo_o(timer_lo_o),
 .analyse_i(analyse_i),
 .errorin_i(errorin_i),
 .eventreq_i(eventreq_i),
 .eventack_o(eventack_o),
 .eventwaiting_o(eventwaiting_o),
 .boot_iptr_i(boot_iptr_i),
 .boot_en_i(boot_en_i),
 .bootfromrom_i(bootfromrom_i),
 .load_en_i(load_en_i),
 .load_widx_i(load_widx_i),
 .load_data_i(load_data_i),
 .trace_valid_o(trace_valid_o),
 .trace_pc_o(trace_pc_o),
 .trace_fn_o(trace_fn_o),
 .trace_op_o(trace_op_o),
 .trace_a_o(trace_a_o),
 .trace_b_o(trace_b_o),
 .trace_c_o(trace_c_o),
 .trace_wptr_o(trace_wptr_o),
 .wr_valid_o(wr_valid_o),
 .wr_addr_o(wr_addr_o),
 .wr_data_o(wr_data_o),
 .wr_be_o(wr_be_o),
 .e_we_o(e_we_o),
 .e_waddr_o(e_waddr_o),
 .e_wbe_o(e_wbe_o),
 .e_wdata_o(e_wdata_o),
 .error_o(error_o),
 .errorpin_o(errorpin_o),
 .halted_o(halted_o),
 .boot_done_o(boot_done_o),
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
 assign debug_dma_read_o = dut.eng_mem_req && !dut.eng_mem_wr;
 assign debug_dma_ready_o = dut.eng_mem_ready;
 assign debug_state_o = dut.core.state;
 assign debug_a_o = dut.core.areg;
 assign debug_b_o = dut.core.breg;
 assign debug_w_o = dut.core.wdesc;
 assign debug_i_o = halted_o ? dut.core.analyse_iptr_r : (dut.core.state == 0) ? (dut.core.fetch_addr | {30'b0,dut.core.fetch_ibyte}) : dut.core.pc_now;
 assign debug_status_o = dut.core.status_reg;
 assign debug_j0_o = dut.core.j0break_r;
 assign debug_alarm0_o = dut.core.ten0_r;
 assign debug_alarm1_o = dut.core.ten1_r;
 assign debug_fetch_o = dut.core.mem_start;
 assign debug_head0_o = dut.core.core_bank.r[1];
 assign debug_head1_o = dut.core.core_bank.r[2];
endmodule
`default_nettype wire
