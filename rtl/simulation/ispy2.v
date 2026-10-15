// ispy2 - routed two-node T425 network for the ispy integration harness.
//
// Two unmodified t425_top instances share one clock/reset. Node 0's Link0
// parallel byte lane is brought out to the harness (which exposes it over the
// AF_UNIX socket that ispy speaks); node 0's Link1 is cross-wired to node 1's
// Link1 (data+valid one way, ack the other). Both cores are in link-boot mode
// (boot_en_i driven by the harness), so node 0 count-loads its bootstrap from
// the host and node 1 count-loads its bootstrap from node 0 over the network
// link - the standard transputer network bring-up.
//
// Direction mapping (per t425_top's flat lane encoding):
//   node0.Link1 out (d+valid) -> node1.Link1 in
//   node0.Link1 out_ack       <- node1.Link1 in_ack
//   node1.Link1 out (d+valid) -> node0.Link1 in
//   node1.Link1 out_ack       <- node0.Link1 in_ack
//
// All other link lanes are tied off. Per-core trace / write / engine-RAM
// observation / error ports are brought out, as in soc2.v, so a harness can
// mirror and diff each core.

`default_nettype none

module ispy2 #(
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

    // -------- node0 host link (its Link0) --------
    input  wire [7:0]  host_in_d_i,
    input  wire        host_in_valid_i,
    output wire        host_in_ack_o,
    output wire [7:0]  host_out_d_o,
    output wire        host_out_valid_o,
    input  wire        host_out_ack_i,

    // -------- node 0 --------
    input  wire [31:0] boot0_iptr_i,
    input  wire        boot0_en_i,
    input  wire        load0_en_i,
    input  wire [9:0]  load0_widx_i,
    input  wire [31:0] load0_data_i,
    input  wire        analyse0_i,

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

    output wire        e0_we_o,
    output wire [31:0] e0_waddr_o,
    output wire [3:0]  e0_wbe_o,
    output wire [31:0] e0_wdata_o,

    output wire        error0_o,
    output wire        errorpin0_o,
    output wire        halted0_o,

    // -------- node 1 --------
    input  wire [31:0] boot1_iptr_i,
    input  wire        boot1_en_i,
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

    output wire        e1_we_o,
    output wire [31:0] e1_waddr_o,
    output wire [3:0]  e1_wbe_o,
    output wire [31:0] e1_wdata_o,

    output wire        error1_o,
    output wire        errorpin1_o,
    output wire        halted1_o
);

    `include "t425_algorithms.vh"
    `include "t425_device_ids.vh"

    // active cross-wire: node0.Link1 <-> node1.Link1
    /* verilator lint_off PINCONNECTEMPTY */
    wire [7:0] c0_l1_out_d, c0_l1_in_d;
    wire [7:0] c1_l1_out_d, c1_l1_in_d;
    wire       c0_l1_out_valid, c0_l1_out_ack, c0_l1_in_valid, c0_l1_in_ack;
    wire       c1_l1_out_valid, c1_l1_out_ack, c1_l1_in_valid, c1_l1_in_ack;

    // ---------------------------------------------------------------
    // node 0: Link0 -> host socket; Link1 -> node1.Link1; 2/3 tied off.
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
    ) u_node0 (
        .memory_init_hold_i(1'b0),
        .clk_i            (clk_i),
        .rst_i            (rst_i),
        .tick_i           (1'b0),
        .tmr_step_o       (),
        .timer_hi_o       (),
        .timer_lo_o       (),
        .analyse_i        (analyse0_i),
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
        .errorpin_o       (errorpin0_o),
        .halted_o         (halted0_o),
        .boot_done_o      (),

        .link0_out_d_o    (host_out_d_o),
        .link0_out_valid_o(host_out_valid_o),
        .link0_out_ack_i  (host_out_ack_i),
        .link0_in_d_i     (host_in_d_i),
        .link0_in_valid_i (host_in_valid_i),
        .link0_in_ack_o   (host_in_ack_o),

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
    // node 1: link-booted from node0 over Link1; links 0/2/3 tied off.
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
    ) u_node1 (
        .memory_init_hold_i(1'b0),
        .clk_i            (clk_i),
        .rst_i            (rst_i),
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
        .errorpin_o       (errorpin1_o),
        .halted_o         (halted1_o),
        .boot_done_o      (),

        .link0_out_d_o    (),
        .link0_out_valid_o(),
        .link0_out_ack_i  (1'b0),
        .link0_in_d_i     (8'h00),
        .link0_in_valid_i (1'b0),
        .link0_in_ack_o   (),

        .link1_out_d_o    (c1_l1_out_d),
        .link1_out_valid_o(c1_l1_out_valid),
        .link1_out_ack_i  (c1_l1_out_ack),
        .link1_in_d_i     (c1_l1_in_d),
        .link1_in_valid_i (c1_l1_in_valid),
        .link1_in_ack_o   (c1_l1_in_ack),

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

    // -------- zero-glue cross-connect: six nets, one direction each ------
    // node0 TX -> node1 RX
    assign c1_l1_in_d     = c0_l1_out_d;
    assign c1_l1_in_valid = c0_l1_out_valid;
    assign c0_l1_out_ack  = c1_l1_in_ack;

    // node1 TX -> node0 RX
    assign c0_l1_in_d     = c1_l1_out_d;
    assign c0_l1_in_valid = c1_l1_out_valid;
    assign c1_l1_out_ack  = c0_l1_in_ack;

    /* verilator lint_on PINCONNECTEMPTY */

endmodule

`default_nettype wire
