// Hardware integration boundary: no simulation loader or trace fanout.
// Parallel link lanes connect to board-specific serial adaptors. Reset is
// synchronous active-high; tick_i defaults to an external timer clock pulse.
// Native core ports attach to the physical memory scheduler. Startup
// holds CPU execution while raw reset alone controls link receive readiness.
// No PLL, fabric clock generation, loader, trace ports or backend0 activation.
`default_nettype none
module t425_memory_top #(
    // Production builds omit observation. Integration fixtures may enable
    // internal observation for assertions without adding public trace ports.
    parameter integer ENABLE_OBSERVATION = 0,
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
    // Attached memory is independent from the still-unsupported backend0.
    parameter integer MEMORY_CONFIG_SOURCE = MEMORY_CONFIG_PINS,
    parameter integer MEMORY_PRESET = MEMORY_PRESET_MEMAD31,
    parameter integer POST_CONFIG_CLOCKIN_PERIODS = 0,
    parameter integer T1_TM = 4,
    parameter integer T2_TM = 4,
    parameter integer T3_TM = 4,
    parameter integer T4_TM = 4,
    parameter integer T5_TM = 4,
    parameter integer T6_TM = 4,
    parameter integer S1_TM = 31,
    parameter integer S2_DELAY_TM = 30,
    parameter integer S3_DELAY_TM = 30,
    parameter integer S4_DELAY_TM = 18,
    parameter integer EARLY_WRITE = 0,
    parameter integer REFRESH_ENABLED = 1,
    parameter integer REFRESH_CLOCKIN_PERIODS = 72,
    parameter integer ACCURATE_INSTRUCTION_TIMING = 0
) (
    // Board clock logic supplies exact related 2x clocks and ClockIn events.
    input wire tm_clk_i,
    input wire clockin_ce_i,
    input wire power_rst_i,
    input wire mem_config_i,
    input wire mem_wait_i,
    input wire dma_req_i,
    output wire dma_granted_o,
    output wire refresh_pending_o,
    input wire [31:0] pad_data_i,
    output wire [31:0] pad_data_o,
    output wire [3:0] pad_oe_o,
    output wire not_mem_rd_o,
    output wire [3:0] not_mem_wrb_o,
    output wire [4:0] not_mem_s_o,
    output wire not_mem_rf_o,
    output wire memory_ready_o,
    // These diagnostic levels originate in Tm domain; board consumers must
    // sample under the declared related-clock contract or synchronize them.
    output wire retained_config_valid_o,
    output wire retained_config_invalid_o,
    output wire config_wait_limit_o,
    output wire config_active_o,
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

    input  wire        bootfromrom_i, // BootFromROM entry select (Phase 7b)
    output wire        error_o,
    output wire        errorpin_o, // datasheet Error pin: ErrorFlag | ErrorIn
    output wire        halted_o, // scheduler idle (no runnable process)
    output wire        boot_done_o, // link count-load complete (Phase 4d)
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
    // Defaults use the same public selector values as t425_memory_presets.vh.
    // Explicit build overrides can leave these named defaults unused.
    /* verilator lint_off UNUSEDPARAM */
    localparam integer MEMORY_CONFIG_PINS = 0;
    localparam integer MEMORY_PRESET_MEMAD31 = 31;
    /* verilator lint_on UNUSEDPARAM */
    wire mem_req;
    wire mem_wr;
    wire mem_ready;
    wire [31:0] mem_addr;
    wire [31:0] mem_wdata;
    wire [31:0] mem_rdata;
    wire [3:0] mem_wbe;
    wire raw_reset = rst_i | power_rst_i;
    // Match t425_hw's asynchronous EventReq boundary. Memory startup holds
    // CPU execution, but must not reset or bypass the input synchroniser.
    (* ASYNC_REG = "TRUE" *) reg eventreq_meta_r, eventreq_sync_r;
    reg eventreq_valid_r;
    always @(posedge clk_i) begin
        // Sample throughout reset so its last level can distinguish a held
        // request from a fresh assertion immediately after reset release.
        eventreq_meta_r <= eventreq_i;
        eventreq_sync_r <= eventreq_meta_r;
        if (raw_reset) eventreq_valid_r <= 1'b0;
        else eventreq_valid_r <= 1'b1;
    end
    t425_memory #(
        .MEMORY_CONFIG_SOURCE(MEMORY_CONFIG_SOURCE),
        .MEMORY_PRESET(MEMORY_PRESET),
        .POST_CONFIG_CLOCKIN_PERIODS(POST_CONFIG_CLOCKIN_PERIODS),
        .T1_TM(T1_TM),
        .T2_TM(T2_TM),
        .T3_TM(T3_TM),
        .T4_TM(T4_TM),
        .T5_TM(T5_TM),
        .T6_TM(T6_TM),
        .S1_TM(S1_TM),
        .S2_DELAY_TM(S2_DELAY_TM),
        .S3_DELAY_TM(S3_DELAY_TM),
        .S4_DELAY_TM(S4_DELAY_TM),
        .EARLY_WRITE(EARLY_WRITE),
        .REFRESH_ENABLED(REFRESH_ENABLED),
        .REFRESH_CLOCKIN_PERIODS(REFRESH_CLOCKIN_PERIODS)
    ) memory (
        .cpu_clk_i(clk_i),
        .tm_clk_i(tm_clk_i),
        .clockin_ce_i(clockin_ce_i),
        .power_rst_i(power_rst_i),
        .rst_i(rst_i),
        .analyse_i(analyse_i),
        .mem_req_i(mem_req),
        .mem_addr_i(mem_addr),
        .mem_wr_i(mem_wr),
        .mem_wbe_i(mem_wbe),
        .mem_wdata_i(mem_wdata),
        .mem_ready_o(mem_ready),
        .mem_rdata_o(mem_rdata),
        .memory_ready_o(memory_ready_o),
        .retained_config_valid_o(retained_config_valid_o),
        .retained_config_invalid_o(retained_config_invalid_o),
        .config_wait_limit_o(config_wait_limit_o),
        .config_active_o(config_active_o),
        .mem_config_i(mem_config_i),
        .mem_wait_i(mem_wait_i),
        .dma_req_i(dma_req_i),
        .dma_granted_o(dma_granted_o),
        .refresh_pending_o(refresh_pending_o),
        .pad_data_i(pad_data_i),
        .pad_data_o(pad_data_o),
        .pad_oe_o(pad_oe_o),
        .not_mem_rd_o(not_mem_rd_o),
        .not_mem_wrb_o(not_mem_wrb_o),
        .not_mem_s_o(not_mem_s_o),
        .not_mem_rf_o(not_mem_rf_o)
    );
    /* verilator lint_off PINCONNECTEMPTY */
    t425_top #(
        .ENABLE_OBSERVATION(ENABLE_OBSERVATION),
        .MEMORY_BACKEND(MEMORY_NATIVE),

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
        .ext_mem_req_o(mem_req),
        .ext_mem_addr_o(mem_addr),
        .ext_mem_wr_o(mem_wr),
        .ext_mem_wbe_o(mem_wbe),
        .ext_mem_wdata_o(mem_wdata),
        .ext_mem_ready_i(mem_ready),
        .ext_mem_rdata_i(mem_rdata),
        .clk_i(clk_i),
        .rst_i(raw_reset),
        .memory_init_hold_i(!memory_ready_o),
        .tick_i(tick_i),
        .tmr_step_o(tmr_step_o),
        .timer_hi_o(timer_hi_o),
        .timer_lo_o(timer_lo_o),
        .analyse_i(analyse_i),
        .errorin_i(errorin_i),
        .eventreq_i(raw_reset || !eventreq_valid_r || eventreq_sync_r),
        .eventack_o(eventack_o),
        .eventwaiting_o(eventwaiting_o),

        .bootfromrom_i(bootfromrom_i),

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
    /* verilator lint_on PINCONNECTEMPTY */
endmodule
`default_nettype wire
