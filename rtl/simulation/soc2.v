// soc2 - two T425 cores on one clock, cross-wired by ports alone (Phase 4b).
//
// This is the two-core de-risking SoC for PLAN.md section 5 ("two occam
// cores exchange over a cross-wired parallel link with zero glue logic"):
// two unmodified t425_top instances, one shared clock/reset, and exactly one
// parallel-link pair joined port-to-port. The T425's link fabric is designed
// for grid/ring topologies, which pair link1 of one node with link2 of the
// next, so the smoke wiring here is core0.Link1 <-> core1.Link2. Nothing
// else is between the cores: no arbitration, no shared medium, no glue.
//
// Direction mapping (per PLAN.md section 2's port encoding):
//   core0.Link1 out (d+valid) -> core1.Link2 in
//   core0.Link1 out_ack       <- core1.Link2 in_ack
//   core1.Link2 out (d+valid) -> core0.Link1 in
//   core1.Link2 out_ack       <- core0.Link1 in_ack
//
// Link0 on each core is an external host bootstrap endpoint. All remaining
// unused lanes are tied off; the only inter-core path is the cross-connect. The per-core trace / write / load / error ports are
// brought out so the two-core harness can record and diff each core.

`default_nettype none

module soc2 #(
    // Shared identity for every node; independent of instruction features.
    parameter [31:0] DEVICE_ID = DEVICE_ID_T425_A,
    parameter integer INCLUDE_T800_OPS = 0,
    parameter integer INCLUDE_T805_FPU = 0,
    // Serial algorithms preserve the documented counted execution timing.
    parameter integer SHIFT_ALGORITHM = SHIFTER_SERIAL,
    parameter integer NORM_ALGORITHM = NORMALIZER_SERIAL,
    parameter integer BITCNT_ALGORITHM = BITCOUNTER_SERIAL,
    parameter integer MOVE2D_ALGORITHM = MOVE2D_T425,
    parameter integer CRC_ALGORITHM = CRC_SERIAL,
    parameter integer MUL_ALGORITHM = MULTIPLIER_SHIFT_ADD,
    parameter integer DIV_ALGORITHM = DIVIDER_NONRESTORING,
    parameter integer ACCURATE_INSTRUCTION_TIMING = 0
)(
    input  wire        clk_i,
    input  wire        rst_i,   // synchronous, active-high

    // -------- core 0 --------
    input  wire [7:0]  host0_in_d_i,
    input  wire        host0_in_valid_i,
    output wire        host0_in_ack_o,
    input  wire [31:0] boot0_iptr_i,
    input  wire        boot0_en_i,   // link-boot mode (Phase 4d)
    input  wire        load0_en_i,
    input  wire [9:0]  load0_widx_i,
    input  wire [31:0] load0_data_i,

    output wire        trace0_valid_o,
    output wire [31:0] trace0_pc_o,
    output wire [3:0]  trace0_fn_o,
    output wire [31:0] trace0_op_o,
    output wire [31:0] trace0_a_o,
    output wire [31:0] trace0_b_o,
    output wire [31:0] trace0_c_o,
    output wire [31:0] trace0_wptr_o,

    output wire        wr0_valid_o,
    output wire        wr0_copy_word_o,
    output wire [31:0] wr0_addr_o,
    output wire [31:0] wr0_data_o,
    output wire [3:0]  wr0_be_o,

    // core0 engine RAM write observation (testbench mirror; M5)
    output wire        e0_we_o,
    output wire [31:0] e0_waddr_o,
    output wire [3:0]  e0_wbe_o,
    output wire [31:0] e0_wdata_o,

    output wire        error0_o,
    output wire        halted0_o,

    // -------- core 1 --------
    input  wire [7:0]  host1_in_d_i,
    input  wire        host1_in_valid_i,
    output wire        host1_in_ack_o,
    input  wire [31:0] boot1_iptr_i,
    input  wire        boot1_en_i,   // link-boot mode (Phase 4d)
    input  wire        load1_en_i,
    input  wire [9:0]  load1_widx_i,
    input  wire [31:0] load1_data_i,

    output wire        trace1_valid_o,
    output wire [31:0] trace1_pc_o,
    output wire [3:0]  trace1_fn_o,
    output wire [31:0] trace1_op_o,
    output wire [31:0] trace1_a_o,
    output wire [31:0] trace1_b_o,
    output wire [31:0] trace1_c_o,
    output wire [31:0] trace1_wptr_o,

    output wire        wr1_valid_o,
    output wire        wr1_copy_word_o,
    output wire [31:0] wr1_addr_o,
    output wire [31:0] wr1_data_o,
    output wire [3:0]  wr1_be_o,

    // core1 engine RAM write observation (testbench mirror; M5)
    output wire        e1_we_o,
    output wire [31:0] e1_waddr_o,
    output wire [3:0]  e1_wbe_o,
    output wire [31:0] e1_wdata_o,

    output wire        error1_o,
    output wire        halted1_o
);

    `include "t425_algorithms.vh"
    `include "t425_device_ids.vh"

    // active cross-wire: core0.Link1 <-> core1.Link2
    // The cores' unused link lanes and boot_done outputs are left open on
    // purpose (documented topology), so silence PINCONNECTEMPTY here.
    /* verilator lint_off PINCONNECTEMPTY */
    wire [7:0] c0_l1_out_d,  c0_l1_in_d;
    wire [7:0] c1_l2_out_d,  c1_l2_in_d;
    wire       c0_l1_out_valid, c0_l1_out_ack, c0_l1_in_valid, c0_l1_in_ack;
    wire       c1_l2_out_valid, c1_l2_out_ack, c1_l2_in_valid, c1_l2_in_ack;

    // ---------------------------------------------------------------
    // core 0: Link1 drives core1's Link2 in-lane, and its own in-lane is
    // fed by core1's Link2 out-lane. Links 0/2/3 are unused -> tied off.
    // ---------------------------------------------------------------
    t425_top #(
        .DEVICE_ID(DEVICE_ID),
        .INCLUDE_T800_OPS(INCLUDE_T800_OPS),
        .INCLUDE_T805_FPU(INCLUDE_T805_FPU),
        .SHIFT_ALGORITHM(SHIFT_ALGORITHM),
        .NORM_ALGORITHM(NORM_ALGORITHM),
        .BITCNT_ALGORITHM(BITCNT_ALGORITHM),
        .MOVE2D_ALGORITHM(MOVE2D_ALGORITHM),
        .CRC_ALGORITHM(CRC_ALGORITHM),
        .MUL_ALGORITHM(MUL_ALGORITHM),
        .DIV_ALGORITHM(DIV_ALGORITHM),
        .ACCURATE_INSTRUCTION_TIMING(ACCURATE_INSTRUCTION_TIMING)
    ) u_core0 (
        .memory_init_hold_i(1'b0),
        .clk_i            (clk_i),
        .rst_i            (rst_i),
        // Phase 7 timer tick: SELF_TICK default (1) uses the core's own
        // quantum pulse, so the external tick is unused; tmr_step_o is an
        // observation output only (explicit empty connection keeps lint at
        // 0 PINMISSING warnings).
        .tick_i           (1'b0),
        .tmr_step_o       (),
        .timer_hi_o       (),
        .timer_lo_o       (),
        .analyse_i        (1'b0),
        .errorin_i        (1'b0),
        .eventreq_i       (1'b0),
        .eventack_o       (),
        .eventwaiting_o   (),
        .boot_iptr_i      (boot0_iptr_i),
        .boot_en_i        (boot0_en_i),
        .bootfromrom_i    (1'b0),
        .ext_mem_req_o(),
        .ext_mem_addr_o(),
        .ext_mem_wr_o(),
        .ext_mem_wbe_o(),
        .ext_mem_wdata_o(),
        .ext_mem_ready_i(1'b0),
        .ext_mem_rdata_i(32'b0),
        .load_en_i        (load0_en_i),
        .load_widx_i      (load0_widx_i),
        .load_data_i      (load0_data_i),
        .trace_valid_o    (trace0_valid_o),
        .trace_pc_o       (trace0_pc_o),
        .trace_fn_o       (trace0_fn_o),
        .trace_op_o       (trace0_op_o),
        .trace_a_o        (trace0_a_o),
        .trace_b_o        (trace0_b_o),
        .trace_c_o        (trace0_c_o),
        .trace_wptr_o     (trace0_wptr_o),
        .wr_valid_o       (wr0_valid_o),
        .wr_copy_word_o(wr0_copy_word_o),
        .wr_addr_o        (wr0_addr_o),
        .wr_data_o        (wr0_data_o),
        .wr_be_o          (wr0_be_o),
        .e_we_o           (e0_we_o),
        .e_waddr_o        (e0_waddr_o),
        .e_wbe_o          (e0_wbe_o),
        .e_wdata_o        (e0_wdata_o),
        .error_o          (error0_o),
        .errorpin_o       (),
        .halted_o         (halted0_o),
        .boot_done_o      (),

        .link0_out_d_o    (),            // unused
        .link0_out_valid_o(),
        .link0_out_ack_i  (1'b0),
        .link0_in_d_i     (host0_in_d_i),
        .link0_in_valid_i (host0_in_valid_i),
        .link0_in_ack_o   (host0_in_ack_o),

        .link1_out_d_o    (c0_l1_out_d),
        .link1_out_valid_o(c0_l1_out_valid),
        .link1_out_ack_i  (c0_l1_out_ack),
        .link1_in_d_i     (c0_l1_in_d),
        .link1_in_valid_i (c0_l1_in_valid),
        .link1_in_ack_o   (c0_l1_in_ack),

        .link2_out_d_o    (),
        .link2_out_valid_o(),
        .link2_out_ack_i  (1'b0),
        .link2_in_d_i     (8'h00),
        .link2_in_valid_i (1'b0),
        .link2_in_ack_o   (),

        .link3_out_d_o    (),
        .link3_out_valid_o(),
        .link3_out_ack_i  (1'b0),
        .link3_in_d_i     (8'h00),
        .link3_in_valid_i (1'b0),
        .link3_in_ack_o   ()
    );

    // ---------------------------------------------------------------
    // Core 1: network on Link2, host bootstrap on Link0; links 1/3 idle.
    // ---------------------------------------------------------------
    t425_top #(
        .DEVICE_ID(DEVICE_ID),
        .INCLUDE_T800_OPS(INCLUDE_T800_OPS),
        .INCLUDE_T805_FPU(INCLUDE_T805_FPU),
        .SHIFT_ALGORITHM(SHIFT_ALGORITHM),
        .NORM_ALGORITHM(NORM_ALGORITHM),
        .BITCNT_ALGORITHM(BITCNT_ALGORITHM),
        .MOVE2D_ALGORITHM(MOVE2D_ALGORITHM),
        .CRC_ALGORITHM(CRC_ALGORITHM),
        .MUL_ALGORITHM(MUL_ALGORITHM),
        .DIV_ALGORITHM(DIV_ALGORITHM),
        .ACCURATE_INSTRUCTION_TIMING(ACCURATE_INSTRUCTION_TIMING)
    ) u_core1 (
        .memory_init_hold_i(1'b0),
        .clk_i            (clk_i),
        .rst_i            (rst_i),
        // Phase 7 timer tick: see u_core0 (SELF_TICK default).
        .tick_i           (1'b0),
        .tmr_step_o       (),
        .timer_hi_o       (),
        .timer_lo_o       (),
        .analyse_i        (1'b0),
        .errorin_i        (1'b0),
        .eventreq_i       (1'b0),
        .eventack_o       (),
        .eventwaiting_o   (),
        .boot_iptr_i      (boot1_iptr_i),
        .boot_en_i        (boot1_en_i),
        .bootfromrom_i    (1'b0),
        .ext_mem_req_o(),
        .ext_mem_addr_o(),
        .ext_mem_wr_o(),
        .ext_mem_wbe_o(),
        .ext_mem_wdata_o(),
        .ext_mem_ready_i(1'b0),
        .ext_mem_rdata_i(32'b0),
        .load_en_i        (load1_en_i),
        .load_widx_i      (load1_widx_i),
        .load_data_i      (load1_data_i),
        .trace_valid_o    (trace1_valid_o),
        .trace_pc_o       (trace1_pc_o),
        .trace_fn_o       (trace1_fn_o),
        .trace_op_o       (trace1_op_o),
        .trace_a_o        (trace1_a_o),
        .trace_b_o        (trace1_b_o),
        .trace_c_o        (trace1_c_o),
        .trace_wptr_o     (trace1_wptr_o),
        .wr_valid_o       (wr1_valid_o),
        .wr_copy_word_o(wr1_copy_word_o),
        .wr_addr_o        (wr1_addr_o),
        .wr_data_o        (wr1_data_o),
        .wr_be_o          (wr1_be_o),
        .e_we_o           (e1_we_o),
        .e_waddr_o        (e1_waddr_o),
        .e_wbe_o          (e1_wbe_o),
        .e_wdata_o        (e1_wdata_o),
        .error_o          (error1_o),
        .errorpin_o       (),
        .halted_o         (halted1_o),
        .boot_done_o      (),

        .link0_out_d_o    (),
        .link0_out_valid_o(),
        .link0_out_ack_i  (1'b0),
        .link0_in_d_i     (host1_in_d_i),
        .link0_in_valid_i (host1_in_valid_i),
        .link0_in_ack_o   (host1_in_ack_o),

        .link1_out_d_o    (),
        .link1_out_valid_o(),
        .link1_out_ack_i  (1'b0),
        .link1_in_d_i     (8'h00),
        .link1_in_valid_i (1'b0),
        .link1_in_ack_o   (),

        .link2_out_d_o    (c1_l2_out_d),
        .link2_out_valid_o(c1_l2_out_valid),
        .link2_out_ack_i  (c1_l2_out_ack),
        .link2_in_d_i     (c1_l2_in_d),
        .link2_in_valid_i (c1_l2_in_valid),
        .link2_in_ack_o   (c1_l2_in_ack),

        .link3_out_d_o    (),
        .link3_out_valid_o(),
        .link3_out_ack_i  (1'b0),
        .link3_in_d_i     (8'h00),
        .link3_in_valid_i (1'b0),
        .link3_in_ack_o   ()
    );

    // -------- zero-glue cross-connect: six nets, one direction each ------
    // core0 TX -> core1 RX
    assign c1_l2_in_d     = c0_l1_out_d;
    assign c1_l2_in_valid = c0_l1_out_valid;
    assign c0_l1_out_ack  = c1_l2_in_ack;

    // core1 TX -> core0 RX
    assign c0_l1_in_d     = c1_l2_out_d;
    assign c0_l1_in_valid = c1_l2_out_valid;
    assign c1_l2_out_ack  = c0_l1_in_ack;

    /* verilator lint_on PINCONNECTEMPTY */

endmodule

`default_nettype wire
