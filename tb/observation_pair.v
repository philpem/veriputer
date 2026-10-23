// Compare explicit observation opt-in against the production default.
// Read-only checker signals never drive CPU inputs or host scheduling.
`default_nettype none
module observation_pair #(
    parameter integer SELF_TICK=0,
    parameter integer SYNC_TICK=0,
    parameter integer ACCURATE_INSTRUCTION_TIMING=0,
    parameter integer INCLUDE_T800_OPS=0,
    parameter integer INCLUDE_T805_FPU=0,
    parameter integer READ_LATENCY=2
)(
    input wire clk_i, rst_i, tick_i, analyse_i, errorin_i, eventreq_i, bootfromrom_i,
    input wire rom_load_en_i,
    input wire [13:0] rom_load_widx_i,
    input wire [31:0] rom_load_data_i,
    output wire [7:0] difference_o,
    output wire [31:0] timer_hi_o, timer_lo_o,
    output wire tmr_step_o, eventack_o, eventwaiting_o, error_o, errorpin_o,
    output wire halted_o, boot_done_o, memory_req_o, configured_self_tick_o, configured_sync_tick_o,
    output wire [31:0] memory_addr_o,
    output wire off_observation_nonzero_o, class_mismatch_o,
    output wire [3:0] on_observation_activity_o,
    output wire [6:0] debug0_control_o, debug0_mem_flags_o,
    output wire [31:0] debug0_mem_addr_o, debug0_mem_wdata_o, debug0_mem_rdata_o,
    output wire [31:0] debug0_link_data_o, debug0_timer_hi_o, debug0_timer_lo_o,
    output wire [3:0] debug0_link_valid_o, debug0_link_ack_o,
    output wire [6:0] debug1_control_o, debug1_mem_flags_o,
    output wire [31:0] debug1_mem_addr_o, debug1_mem_wdata_o, debug1_mem_rdata_o,
    output wire [31:0] debug1_link_data_o, debug1_timer_hi_o, debug1_timer_lo_o,
    output wire [3:0] debug1_link_valid_o, debug1_link_ack_o,
    input wire [7:0] link0_in_d_i,
    input wire link0_in_valid_i, link0_out_ack_i,
    output wire [7:0] link0_out_d_o,
    output wire link0_out_valid_o, link0_in_ack_o,
    input wire [7:0] link1_in_d_i,
    input wire link1_in_valid_i, link1_out_ack_i,
    output wire [7:0] link1_out_d_o,
    output wire link1_out_valid_o, link1_in_ack_o,
    input wire [7:0] link2_in_d_i,
    input wire link2_in_valid_i, link2_out_ack_i,
    output wire [7:0] link2_out_d_o,
    output wire link2_out_valid_o, link2_in_ack_o,
    input wire [7:0] link3_in_d_i,
    input wire link3_in_valid_i, link3_out_ack_i,
    output wire [7:0] link3_out_d_o,
    output wire link3_out_valid_o, link3_in_ack_o
);
wire [0:0] off_trace_valid;
wire [31:0] off_trace_pc;
wire [3:0] off_trace_fn;
wire [31:0] off_trace_op;
wire [31:0] off_trace_a;
wire [31:0] off_trace_b;
wire [31:0] off_trace_c;
wire [31:0] off_trace_wptr;
wire [0:0] off_wr_valid;
wire [31:0] off_wr_addr;
wire [31:0] off_wr_data;
wire [3:0] off_wr_be;
wire [0:0] off_wr_copy_word;
wire [0:0] off_fp_trace_valid;
wire [0:0] off_fp_complete_valid;
wire [31:0] off_fp_complete_pc;
wire [31:0] off_fp_complete_op;
wire [63:0] off_fp_trace_fa;
wire [63:0] off_fp_trace_fb;
wire [63:0] off_fp_trace_fc;
wire [2:0] off_fp_trace_double;
wire [1:0] off_fp_trace_round;
wire [0:0] off_fp_trace_error;
wire [31:0] off_fp_trace_wdesc;
wire [0:0] off_e_we;
wire [31:0] off_e_waddr;
wire [31:0] off_e_wdata;
wire [3:0] off_e_wbe;
wire n0_tmr_step;
wire n0_eventack;
wire n0_eventwaiting;
wire n0_error;
wire n0_errorpin;
wire n0_halted;
wire n0_boot_done;
wire [31:0] n0_timer_hi, n0_timer_lo;
wire n0_req, n0_wr, n0_ready;
wire [31:0] n0_addr, n0_wdata, n0_rdata;
wire [3:0] n0_be;
wire [7:0] n0_l0_data; wire n0_l0_valid, n0_l0_ack;
wire [7:0] n0_l1_data; wire n0_l1_valid, n0_l1_ack;
wire [7:0] n0_l2_data; wire n0_l2_valid, n0_l2_ack;
wire [7:0] n0_l3_data; wire n0_l3_valid, n0_l3_ack;
sim_rom #(.READ_LATENCY(READ_LATENCY)) rom0 (
.clk_i(clk_i),.rst_i(rst_i),.rom_load_en_i(rom_load_en_i),
.rom_load_widx_i(rom_load_widx_i),.rom_load_data_i(rom_load_data_i),
.mem_req_i(n0_req),.mem_addr_i(n0_addr),.mem_wr_i(n0_wr),
.mem_wbe_i(n0_be),.mem_wdata_i(n0_wdata),
.mem_ready_o(n0_ready),.mem_rdata_o(n0_rdata));
t425_top #(.ENABLE_OBSERVATION(1),.MEMORY_BACKEND(1),
.SELF_TICK(SELF_TICK),.SYNC_TICK(SYNC_TICK),
.ACCURATE_INSTRUCTION_TIMING(ACCURATE_INSTRUCTION_TIMING),
.INCLUDE_T800_OPS(INCLUDE_T800_OPS),.INCLUDE_T805_FPU(INCLUDE_T805_FPU)) cpu0 (
.clk_i(clk_i),
.rst_i(rst_i),
.tick_i(tick_i),
.memory_init_hold_i(1'b0),
.bootfromrom_i(bootfromrom_i),
.analyse_i(analyse_i),
.errorin_i(errorin_i),
.eventreq_i(eventreq_i),
.tmr_step_o(n0_tmr_step),
.eventack_o(n0_eventack),
.eventwaiting_o(n0_eventwaiting),
.error_o(n0_error),
.errorpin_o(n0_errorpin),
.halted_o(n0_halted),
.boot_done_o(n0_boot_done),
.timer_hi_o(n0_timer_hi),
.timer_lo_o(n0_timer_lo),
.ext_mem_req_o(n0_req),
.ext_mem_addr_o(n0_addr),
.ext_mem_wr_o(n0_wr),
.ext_mem_wbe_o(n0_be),
.ext_mem_wdata_o(n0_wdata),
.ext_mem_ready_i(n0_ready),
.ext_mem_rdata_i(n0_rdata),
.link0_in_d_i(link0_in_d_i),
.link0_in_valid_i(link0_in_valid_i),
.link0_out_ack_i(link0_out_ack_i),
.link0_out_d_o(n0_l0_data),
.link0_out_valid_o(n0_l0_valid),
.link0_in_ack_o(n0_l0_ack),
.link1_in_d_i(link1_in_d_i),
.link1_in_valid_i(link1_in_valid_i),
.link1_out_ack_i(link1_out_ack_i),
.link1_out_d_o(n0_l1_data),
.link1_out_valid_o(n0_l1_valid),
.link1_in_ack_o(n0_l1_ack),
.link2_in_d_i(link2_in_d_i),
.link2_in_valid_i(link2_in_valid_i),
.link2_out_ack_i(link2_out_ack_i),
.link2_out_d_o(n0_l2_data),
.link2_out_valid_o(n0_l2_valid),
.link2_in_ack_o(n0_l2_ack),
.link3_in_d_i(link3_in_d_i),
.link3_in_valid_i(link3_in_valid_i),
.link3_out_ack_i(link3_out_ack_i),
.link3_out_d_o(n0_l3_data),
.link3_out_valid_o(n0_l3_valid),
.link3_in_ack_o(n0_l3_ack));
wire n1_tmr_step;
wire n1_eventack;
wire n1_eventwaiting;
wire n1_error;
wire n1_errorpin;
wire n1_halted;
wire n1_boot_done;
wire [31:0] n1_timer_hi, n1_timer_lo;
wire n1_req, n1_wr, n1_ready;
wire [31:0] n1_addr, n1_wdata, n1_rdata;
wire [3:0] n1_be;
wire [7:0] n1_l0_data; wire n1_l0_valid, n1_l0_ack;
wire [7:0] n1_l1_data; wire n1_l1_valid, n1_l1_ack;
wire [7:0] n1_l2_data; wire n1_l2_valid, n1_l2_ack;
wire [7:0] n1_l3_data; wire n1_l3_valid, n1_l3_ack;
sim_rom #(.READ_LATENCY(READ_LATENCY)) rom1 (
.clk_i(clk_i),.rst_i(rst_i),.rom_load_en_i(rom_load_en_i),
.rom_load_widx_i(rom_load_widx_i),.rom_load_data_i(rom_load_data_i),
.mem_req_i(n1_req),.mem_addr_i(n1_addr),.mem_wr_i(n1_wr),
.mem_wbe_i(n1_be),.mem_wdata_i(n1_wdata),
.mem_ready_o(n1_ready),.mem_rdata_o(n1_rdata));
// Intentionally omit ENABLE_OBSERVATION: this peer checks the hardware default.
t425_top #(.MEMORY_BACKEND(1),
.SELF_TICK(SELF_TICK),.SYNC_TICK(SYNC_TICK),
.ACCURATE_INSTRUCTION_TIMING(ACCURATE_INSTRUCTION_TIMING),
.INCLUDE_T800_OPS(INCLUDE_T800_OPS),.INCLUDE_T805_FPU(INCLUDE_T805_FPU)) cpu1 (
.clk_i(clk_i),
.rst_i(rst_i),
.tick_i(tick_i),
.memory_init_hold_i(1'b0),
.bootfromrom_i(bootfromrom_i),
.analyse_i(analyse_i),
.errorin_i(errorin_i),
.eventreq_i(eventreq_i),
.tmr_step_o(n1_tmr_step),
.eventack_o(n1_eventack),
.eventwaiting_o(n1_eventwaiting),
.error_o(n1_error),
.errorpin_o(n1_errorpin),
.halted_o(n1_halted),
.boot_done_o(n1_boot_done),
.timer_hi_o(n1_timer_hi),
.timer_lo_o(n1_timer_lo),
.trace_valid_o(off_trace_valid),
.trace_pc_o(off_trace_pc),
.trace_fn_o(off_trace_fn),
.trace_op_o(off_trace_op),
.trace_a_o(off_trace_a),
.trace_b_o(off_trace_b),
.trace_c_o(off_trace_c),
.trace_wptr_o(off_trace_wptr),
.wr_valid_o(off_wr_valid),
.wr_addr_o(off_wr_addr),
.wr_data_o(off_wr_data),
.wr_be_o(off_wr_be),
.wr_copy_word_o(off_wr_copy_word),
.fp_trace_valid_o(off_fp_trace_valid),
.fp_complete_valid_o(off_fp_complete_valid),
.fp_complete_pc_o(off_fp_complete_pc),
.fp_complete_op_o(off_fp_complete_op),
.fp_trace_fa_o(off_fp_trace_fa),
.fp_trace_fb_o(off_fp_trace_fb),
.fp_trace_fc_o(off_fp_trace_fc),
.fp_trace_double_o(off_fp_trace_double),
.fp_trace_round_o(off_fp_trace_round),
.fp_trace_error_o(off_fp_trace_error),
.fp_trace_wdesc_o(off_fp_trace_wdesc),
.e_we_o(off_e_we),
.e_waddr_o(off_e_waddr),
.e_wdata_o(off_e_wdata),
.e_wbe_o(off_e_wbe),
.ext_mem_req_o(n1_req),
.ext_mem_addr_o(n1_addr),
.ext_mem_wr_o(n1_wr),
.ext_mem_wbe_o(n1_be),
.ext_mem_wdata_o(n1_wdata),
.ext_mem_ready_i(n1_ready),
.ext_mem_rdata_i(n1_rdata),
.link0_in_d_i(link0_in_d_i),
.link0_in_valid_i(link0_in_valid_i),
.link0_out_ack_i(link0_out_ack_i),
.link0_out_d_o(n1_l0_data),
.link0_out_valid_o(n1_l0_valid),
.link0_in_ack_o(n1_l0_ack),
.link1_in_d_i(link1_in_d_i),
.link1_in_valid_i(link1_in_valid_i),
.link1_out_ack_i(link1_out_ack_i),
.link1_out_d_o(n1_l1_data),
.link1_out_valid_o(n1_l1_valid),
.link1_in_ack_o(n1_l1_ack),
.link2_in_d_i(link2_in_d_i),
.link2_in_valid_i(link2_in_valid_i),
.link2_out_ack_i(link2_out_ack_i),
.link2_out_d_o(n1_l2_data),
.link2_out_valid_o(n1_l2_valid),
.link2_in_ack_o(n1_l2_ack),
.link3_in_d_i(link3_in_d_i),
.link3_in_valid_i(link3_in_valid_i),
.link3_out_ack_i(link3_out_ack_i),
.link3_out_d_o(n1_l3_data),
.link3_out_valid_o(n1_l3_valid),
.link3_in_ack_o(n1_l3_ack));
assign off_observation_nonzero_o = |{off_trace_valid,off_trace_pc,off_trace_fn,off_trace_op,off_trace_a,off_trace_b,off_trace_c,off_trace_wptr,off_wr_valid,off_wr_addr,off_wr_data,off_wr_be,off_wr_copy_word,off_fp_trace_valid,off_fp_complete_valid,off_fp_complete_pc,off_fp_complete_op,off_fp_trace_fa,off_fp_trace_fb,off_fp_trace_fc,off_fp_trace_double,off_fp_trace_round,off_fp_trace_error,off_fp_trace_wdesc,off_e_we,off_e_waddr,off_e_wdata,off_e_wbe};
// Checker-only observation: never feeds CPU inputs or transcript scheduling.
assign on_observation_activity_o = {cpu0.fp_complete_valid_o,
    cpu0.fp_trace_valid_o,cpu0.wr_valid_o,cpu0.trace_valid_o};
assign class_mismatch_o = cpu0.core.retire_deschedules_r != ((cpu0.core.retire_fn_r == 4'h0) || ((cpu0.core.retire_fn_r == 4'hf) && (cpu0.core.retire_op_r == 32'h03 || cpu0.core.retire_op_r == 32'h07 || cpu0.core.retire_op_r == 32'h0b || cpu0.core.retire_op_r == 32'h0e || cpu0.core.retire_op_r == 32'h0f || cpu0.core.retire_op_r == 32'h0d || cpu0.core.retire_op_r == 32'h21 || cpu0.core.retire_op_r == 32'h2b || cpu0.core.retire_op_r == 32'h44 || cpu0.core.retire_op_r == 32'h51 || cpu0.core.retire_op_r == 32'h55)));
assign difference_o[0] = n0_req != n1_req || (n0_req && ({n0_addr,n0_wr,n0_be,n0_wdata} != {n1_addr,n1_wr,n1_be,n1_wdata}));
assign difference_o[1] = {n0_ready,n0_rdata} != {n1_ready,n1_rdata};
assign difference_o[2] = {n0_tmr_step,n0_timer_hi,n0_timer_lo} != {n1_tmr_step,n1_timer_hi,n1_timer_lo};
assign difference_o[3] = {n0_eventack,n0_eventwaiting,n0_error,n0_errorpin,n0_halted,n0_boot_done} != {n1_eventack,n1_eventwaiting,n1_error,n1_errorpin,n1_halted,n1_boot_done};
assign difference_o[4] = n0_l0_ack != n1_l0_ack || n0_l0_valid != n1_l0_valid || (n0_l0_valid && n0_l0_data != n1_l0_data);
assign link0_out_d_o=n0_l0_data; assign link0_out_valid_o=n0_l0_valid; assign link0_in_ack_o=n0_l0_ack;
assign difference_o[5] = n0_l1_ack != n1_l1_ack || n0_l1_valid != n1_l1_valid || (n0_l1_valid && n0_l1_data != n1_l1_data);
assign link1_out_d_o=n0_l1_data; assign link1_out_valid_o=n0_l1_valid; assign link1_in_ack_o=n0_l1_ack;
assign difference_o[6] = n0_l2_ack != n1_l2_ack || n0_l2_valid != n1_l2_valid || (n0_l2_valid && n0_l2_data != n1_l2_data);
assign link2_out_d_o=n0_l2_data; assign link2_out_valid_o=n0_l2_valid; assign link2_in_ack_o=n0_l2_ack;
assign difference_o[7] = n0_l3_ack != n1_l3_ack || n0_l3_valid != n1_l3_valid || (n0_l3_valid && n0_l3_data != n1_l3_data);
assign link3_out_d_o=n0_l3_data; assign link3_out_valid_o=n0_l3_valid; assign link3_in_ack_o=n0_l3_ack;
assign tmr_step_o=n0_tmr_step;
assign eventack_o=n0_eventack;
assign eventwaiting_o=n0_eventwaiting;
assign error_o=n0_error;
assign errorpin_o=n0_errorpin;
assign debug0_control_o = {n0_tmr_step,n0_eventack,n0_eventwaiting,n0_error,n0_errorpin,n0_halted,n0_boot_done};
assign debug0_mem_flags_o = {n0_req,n0_wr,n0_be,n0_ready};
assign debug0_mem_addr_o=n0_addr;
assign debug0_mem_wdata_o=n0_wdata;
assign debug0_mem_rdata_o=n0_rdata;
assign debug0_timer_hi_o=n0_timer_hi;
assign debug0_timer_lo_o=n0_timer_lo;
assign debug0_link_data_o = {n0_l3_data,n0_l2_data,n0_l1_data,n0_l0_data};
assign debug0_link_valid_o = {n0_l3_valid,n0_l2_valid,n0_l1_valid,n0_l0_valid};
assign debug0_link_ack_o = {n0_l3_ack,n0_l2_ack,n0_l1_ack,n0_l0_ack};
assign debug1_control_o = {n1_tmr_step,n1_eventack,n1_eventwaiting,n1_error,n1_errorpin,n1_halted,n1_boot_done};
assign debug1_mem_flags_o = {n1_req,n1_wr,n1_be,n1_ready};
assign debug1_mem_addr_o=n1_addr;
assign debug1_mem_wdata_o=n1_wdata;
assign debug1_mem_rdata_o=n1_rdata;
assign debug1_timer_hi_o=n1_timer_hi;
assign debug1_timer_lo_o=n1_timer_lo;
assign debug1_link_data_o = {n1_l3_data,n1_l2_data,n1_l1_data,n1_l0_data};
assign debug1_link_valid_o = {n1_l3_valid,n1_l2_valid,n1_l1_valid,n1_l0_valid};
assign debug1_link_ack_o = {n1_l3_ack,n1_l2_ack,n1_l1_ack,n1_l0_ack};
assign configured_self_tick_o=(SELF_TICK != 0); assign configured_sync_tick_o=(SYNC_TICK != 0); assign boot_done_o=n0_boot_done;
assign halted_o=n0_halted; assign memory_req_o=n0_req; assign memory_addr_o=n0_addr;
assign timer_hi_o=n0_timer_hi; assign timer_lo_o=n0_timer_lo;
endmodule
`default_nettype wire
