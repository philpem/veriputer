// tb_boot_serial - top-level serial boot integration wrapper (Phase 4d-2).
//
// Wires the REAL t425_top (core + link engine + boot receiver) through the
// Phase 4c bit-serial serializer `link_serial` on physical Link0, and joins
// it to a second `link_serial` acting as the host peer's wire front end. The
// two serializers are cross-wired at the serial pins exactly like
// link_serial_pair, so the host peer upstream speaks the Inmos bit-serial
// protocol and the bytes really cross the wire as start/data/stop frames.
//
// This is test support (it lives in tb/, not in the synthesizable core RTL).
// The host's parallel TX/RX side is brought out for the C++ harness, which
// runs the t425.pdf 3.5/3.6 control-byte protocol (count-load / poke / peek)
// on top of the bit-serial transport. Link0 is the bootstrapping link; the
// core's other three links are tied idle.

`default_nettype none

module tb_boot_serial #(
    parameter [31:0] DEVICE_ID = DEVICE_ID_T425_A,
    parameter integer INCLUDE_T800_OPS = 0,
    parameter integer INCLUDE_T805_FPU = 0,
    parameter integer CLKS_PER_BIT = 4,
    parameter integer OVERSAMPLE   = 4,
    parameter [31:0]  ENTRY_WPTR   = 32'h8000_1000,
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
    input  wire        rst_i,     // synchronous, active-high

    // host peer parallel (engine-side) front end
    input  wire [7:0]  host_td_i,
    input  wire        host_tv_i,
    output wire        host_ta_o,
    output wire [7:0]  host_rd_o,
    output wire        host_rv_o,
    input  wire        host_ra_i,

    // retained bytes are not used by this wrapper (single host peer)
    input  wire [31:0] boot_iptr_i,
    input  wire        boot_en_i,

    input  wire        load_en_i,
    input  wire [9:0]  load_widx_i,
    input  wire [31:0] load_data_i,

    output wire        trace_valid_o,
    output wire [31:0] trace_pc_o,
    output wire [3:0]  trace_fn_o,
    output wire [31:0] trace_op_o,
    output wire [31:0] trace_a_o,
    output wire [31:0] trace_b_o,
    output wire [31:0] trace_c_o,
    output wire [31:0] trace_wptr_o,

    output wire        wr_valid_o,
    output wire        wr_copy_word_o,
    output wire [31:0] wr_addr_o,
    output wire [31:0] wr_data_o,
    output wire [3:0]  wr_be_o,

    output wire        error_o,
    output wire        halted_o,
    output wire        boot_done_o
);

    `include "t425_algorithms.vh"
    `include "t425_device_ids.vh"

    // serial pins joining the two serializers
    wire core_so, host_so;

    // core <-> core_ser parallel lane
    wire [7:0] c_td;
    wire       c_tv, c_ta;
    wire [7:0] c_rd;
    wire       c_rv, c_ra;

    // host <-> host_ser parallel lane is the module's own parallel interface
    link_serial #(
        .CLKS_PER_BIT (CLKS_PER_BIT),
        .OVERSAMPLE   (OVERSAMPLE)
    ) core_ser (
        .clk_i          (clk_i),
        .rst_i          (rst_i),
        .par_tx_d_i     (c_td),
        .par_tx_valid_i (c_tv),
        .par_tx_ack_o   (c_ta),
        .par_rx_d_o     (c_rd),
        .par_rx_valid_o (c_rv),
        .par_rx_ack_i   (c_ra),
        .ser_out_o      (core_so),
        .ser_in_i       (host_so)
    );

    link_serial #(
        .CLKS_PER_BIT (CLKS_PER_BIT),
        .OVERSAMPLE   (OVERSAMPLE)
    ) host_ser (
        .clk_i          (clk_i),
        .rst_i          (rst_i),
        .par_tx_d_i     (host_td_i),
        .par_tx_valid_i (host_tv_i),
        .par_tx_ack_o   (host_ta_o),
        .par_rx_d_o     (host_rd_o),
        .par_rx_valid_o (host_rv_o),
        .par_rx_ack_i   (host_ra_i),
        .ser_out_o      (host_so),
        .ser_in_i       (core_so)
    );

    t425_top #(
        .DEVICE_ID(DEVICE_ID),
        .INCLUDE_T800_OPS(INCLUDE_T800_OPS),
        .INCLUDE_T805_FPU(INCLUDE_T805_FPU),
        .ENTRY_WPTR (ENTRY_WPTR),
        .SHIFT_ALGORITHM(SHIFT_ALGORITHM),
        .NORM_ALGORITHM(NORM_ALGORITHM),
        .BITCNT_ALGORITHM(BITCNT_ALGORITHM),
        .MOVE2D_ALGORITHM(MOVE2D_ALGORITHM),
        .CRC_ALGORITHM(CRC_ALGORITHM),
        .MUL_ALGORITHM(MUL_ALGORITHM),
        .DIV_ALGORITHM(DIV_ALGORITHM),
        .ACCURATE_INSTRUCTION_TIMING(ACCURATE_INSTRUCTION_TIMING)
    ) dut (
        .memory_init_hold_i(1'b0),
        .clk_i        (clk_i),
        .rst_i        (rst_i),
        // core quantum pulse and timer clocks: observation-only here.
        .tmr_step_o   (),
        .timer_hi_o   (),
        .timer_lo_o   (),
        .boot_iptr_i  (boot_iptr_i),
        .boot_en_i    (boot_en_i),
        .load_en_i    (load_en_i),
        .load_widx_i  (load_widx_i),
        .load_data_i  (load_data_i),
        .trace_valid_o(trace_valid_o),
        .trace_pc_o   (trace_pc_o),
        .trace_fn_o   (trace_fn_o),
        .trace_op_o   (trace_op_o),
        .trace_a_o    (trace_a_o),
        .trace_b_o    (trace_b_o),
        .trace_c_o    (trace_c_o),
        .trace_wptr_o (trace_wptr_o),
        .wr_valid_o   (wr_valid_o),
        .wr_copy_word_o(wr_copy_word_o),
        .wr_addr_o    (wr_addr_o),
        .wr_data_o    (wr_data_o),
        .wr_be_o      (wr_be_o),
        .error_o      (error_o),
        .halted_o     (halted_o),
        .boot_done_o  (boot_done_o),
        // Physical Link0 rides the serial wire; the other three links are
        // tied idle (out lanes open, in lanes quiescent).
        .link0_out_d_o    (c_td),
        .link0_out_valid_o(c_tv),
        .link0_out_ack_i  (c_ta),
        .link0_in_d_i     (c_rd),
        .link0_in_valid_i (c_rv),
        .link0_in_ack_o   (c_ra),
        .link1_out_d_o    (),
        .link1_out_valid_o(),
        .link1_out_ack_i  (1'b0),
        .link1_in_d_i     (8'h0),
        .link1_in_valid_i (1'b0),
        .link1_in_ack_o   (),
        .link2_out_d_o    (),
        .link2_out_valid_o(),
        .link2_out_ack_i  (1'b0),
        .link2_in_d_i     (8'h0),
        .link2_in_valid_i (1'b0),
        .link2_in_ack_o   (),
        .link3_out_d_o    (),
        .link3_out_valid_o(),
        .link3_out_ack_i  (1'b0),
        .link3_in_d_i     (8'h0),
        .link3_in_valid_i (1'b0),
        .link3_in_ack_o   ()
    );

endmodule

`default_nettype wire
