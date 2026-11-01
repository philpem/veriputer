// Hardware integration boundary: no simulation loader or trace fanout.
// Parallel link lanes connect to board-specific serial adaptors. Reset is
// synchronous active-high; tick_i defaults to an external timer clock pulse.
// External memory defaults to the synchronous native request/ready boundary.

`default_nettype none

module t425_hw #(

    // Product identity returned by lddevid; retain the historical default.
    parameter [31:0] DEVICE_ID = DEVICE_ID_T425_A,
    parameter integer INT_RAM_WORDS = 1024,
    parameter integer INCLUDE_TEST_OPS = 1,
    parameter integer INCLUDE_T800_OPS = 0,
    parameter integer INCLUDE_T805_FPU = 0,
    parameter integer FPU_USE_DSP = 1,
    parameter integer SELF_TICK = 0,
    parameter integer SYNC_TICK = 0,
    // Serial algorithms preserve the documented counted execution timing.
    parameter integer SHIFT_ALGORITHM = SHIFTER_SERIAL,
    parameter integer NORM_ALGORITHM = NORMALIZER_SERIAL,
    parameter integer BITCNT_ALGORITHM = BITCOUNTER_SERIAL,
    parameter integer MOVE2D_ALGORITHM = MOVE2D_T425,
    parameter integer CRC_ALGORITHM = CRC_SERIAL,
    parameter integer MUL_ALGORITHM = MULTIPLIER_SHIFT_ADD,
    parameter integer DIV_ALGORITHM = DIVIDER_NONRESTORING,
    // MEMORY_T425 is reserved; select native ports or the explicit legacy stub.
    parameter integer MEMORY_BACKEND = MEMORY_NATIVE,
    parameter integer ACCURATE_INSTRUCTION_TIMING = 0
)(
    // Native external memory: synchronous to clk_i. A backend samples a
    // request and completes it on an edge with ready_i high; payload stays
    // stable until that edge. Reset cancels any outstanding request.
    output wire        ext_mem_req_o,
    output wire [31:0] ext_mem_addr_o,
    output wire        ext_mem_wr_o,
    output wire [3:0]  ext_mem_wbe_o,
    output wire [31:0] ext_mem_wdata_o,
    input  wire        ext_mem_ready_i,
    input  wire [31:0] ext_mem_rdata_i,
    input  wire        clk_i,
    input  wire        rst_i,   // synchronous, active-high (see header note)
    input  wire        tick_i,
    output wire        tmr_step_o,
    output wire [31:0] timer_hi_o,
    output wire [31:0] timer_lo_o,
    input  wire        analyse_i,
    input  wire        errorin_i,
    input  wire        eventreq_i,
    output wire        eventack_o,
    output wire        eventwaiting_o,

    input  wire        memory_init_hold_i, // startup-only controller hold
    input  wire        bootfromrom_i, // BootFromROM entry select (Phase 7b)
    output wire        error_o,
    output wire        errorpin_o,        // datasheet Error pin: ErrorFlag | ErrorIn
    output wire        halted_o,          // scheduler idle (no runnable process)
    output wire        boot_done_o,       // link count-load complete (Phase 4d)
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

    `include "t425_algorithms.vh"
    `include "t425_device_ids.vh"

    // EventReq is a held asynchronous level at the hardware boundary
    // (T425 datasheet section 6). The core consumes only the second stage;
    // its edge/ACK state remains in the processor clock domain.
    (* ASYNC_REG = "TRUE" *) reg eventreq_meta_r, eventreq_sync_r;
    reg eventreq_valid_r;
    always @(posedge clk_i) begin
        // Sample throughout reset so its last level can distinguish a held
        // request from a fresh assertion immediately after reset release.
        eventreq_meta_r <= eventreq_i;
        eventreq_sync_r <= eventreq_meta_r;
        if (rst_i) eventreq_valid_r <= 1'b0;
        else eventreq_valid_r <= 1'b1;
    end

    t425_top #(
        .ENABLE_OBSERVATION(0),
        .MEMORY_BACKEND(MEMORY_BACKEND),

        .INT_RAM_WORDS(INT_RAM_WORDS),
        .INCLUDE_TEST_OPS(INCLUDE_TEST_OPS),
        .INCLUDE_T800_OPS(INCLUDE_T800_OPS),
        .INCLUDE_T805_FPU(INCLUDE_T805_FPU),
        .FPU_USE_DSP(FPU_USE_DSP),
        .DEVICE_ID(DEVICE_ID),
        .SELF_TICK(SELF_TICK),
        .SYNC_TICK(SYNC_TICK),
        .SHIFT_ALGORITHM(SHIFT_ALGORITHM),
        .NORM_ALGORITHM(NORM_ALGORITHM),
        .BITCNT_ALGORITHM(BITCNT_ALGORITHM),
        .MOVE2D_ALGORITHM(MOVE2D_ALGORITHM),
        .CRC_ALGORITHM(CRC_ALGORITHM),
        .MUL_ALGORITHM(MUL_ALGORITHM),
        .DIV_ALGORITHM(DIV_ALGORITHM),
        .ACCURATE_INSTRUCTION_TIMING(ACCURATE_INSTRUCTION_TIMING)
    ) u_top (
        .ext_mem_req_o(ext_mem_req_o),
        .ext_mem_addr_o(ext_mem_addr_o),
        .ext_mem_wr_o(ext_mem_wr_o),
        .ext_mem_wbe_o(ext_mem_wbe_o),
        .ext_mem_wdata_o(ext_mem_wdata_o),
        .ext_mem_ready_i(ext_mem_ready_i),
        .ext_mem_rdata_i(ext_mem_rdata_i),
        .clk_i(clk_i),
        .rst_i(rst_i),
        .tick_i(tick_i),
        .tmr_step_o(tmr_step_o),
        .timer_hi_o(timer_hi_o),
        .timer_lo_o(timer_lo_o),
        .analyse_i(analyse_i),
        .errorin_i(errorin_i),
        .eventreq_i(rst_i || !eventreq_valid_r || eventreq_sync_r),
        .eventack_o(eventack_o),
        .eventwaiting_o(eventwaiting_o),

        .bootfromrom_i(bootfromrom_i),
        .memory_init_hold_i(memory_init_hold_i),

        .fp_complete_valid_o(), .fp_complete_pc_o(), .fp_complete_op_o(),
        .fp_trace_valid_o(), .fp_trace_fa_o(), .fp_trace_fb_o(),
        .fp_trace_fc_o(), .fp_trace_double_o(), .fp_trace_round_o(),
        .fp_trace_error_o(), .fp_trace_wdesc_o(),
        .trace_valid_o(),
        .trace_pc_o(),
        .trace_fn_o(),
        .trace_op_o(),
        .trace_a_o(),
        .trace_b_o(),
        .trace_c_o(),
        .trace_wptr_o(),
        .wr_valid_o(),
        .wr_copy_word_o(),
        .wr_addr_o(),
        .wr_data_o(),
        .wr_be_o(),
        .e_we_o(),
        .e_waddr_o(),
        .e_wbe_o(),
        .e_wdata_o(),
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

endmodule

`default_nettype wire
