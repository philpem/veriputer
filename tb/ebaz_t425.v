// Benchmark integration: one parallel C012 host link, 4 KB fast RAM, no
// external memory. This is not a board pinout or a production LiteX bridge.
// Control and host-bus inputs must be synchronous to clk_i.
`default_nettype none
module ebaz_t425 #(
    parameter integer CLOCK_HZ = 50000000,
    parameter integer INCLUDE_T800_OPS = 1,
    parameter integer ACCURATE_INSTRUCTION_TIMING = 1
)(
    input wire clk_i,
    input wire rst_i,
    input wire analyse_i,
    input wire errorin_i,
    output wire error_o,
    input wire [7:0] host_data_i,
    output wire [7:0] host_data_o,
    output wire host_data_oe_o,
    input wire [1:0] host_rs_i,
    input wire host_rnotw_i,
    input wire host_cs_n_i,
    output wire host_input_int_o,
    output wire host_output_int_o
);
    localparam integer TICK_CYCLES = CLOCK_HZ / 1000000;
    function integer clog2;
        input integer value;
        integer i;
        begin
            clog2 = 0;
            for (i = value - 1; i > 0; i = i >> 1) clog2 = clog2 + 1;
        end
    endfunction
    localparam integer TICK_WIDTH = (TICK_CYCLES > 1) ? clog2(TICK_CYCLES) : 1;
    reg [TICK_WIDTH-1:0] tick_count;
    wire tick_us = (tick_count == TICK_CYCLES - 1);
    always @(posedge clk_i) begin
        if (rst_i || tick_us) tick_count <= 0;
        else tick_count <= tick_count + 1'b1;
    end

    wire [7:0] host_tx_data, core_tx_data;
    wire host_tx_valid, host_tx_ack, core_tx_valid, core_tx_ack;
    c012_parallel host_link (
        .clk_i(clk_i), .rst_i(rst_i),
        .d_i(host_data_i), .d_o(host_data_o), .d_oe(host_data_oe_o),
        .rs_i(host_rs_i), .rnotw_i(host_rnotw_i), .cs_n_i(host_cs_n_i),
        .input_int_o(host_input_int_o), .output_int_o(host_output_int_o),
        .lnk_tx_d_o(host_tx_data), .lnk_tx_valid_o(host_tx_valid),
        .lnk_tx_ack_i(host_tx_ack), .lnk_rx_d_i(core_tx_data),
        .lnk_rx_valid_i(core_tx_valid), .lnk_rx_ack_o(core_tx_ack)
    );

    t425_top #(
        .DEVICE_ID(32'd0), .INT_RAM_WORDS(1024),
        .ENABLE_OBSERVATION(0), .INCLUDE_TEST_OPS(1),
        .INCLUDE_T800_OPS(INCLUDE_T800_OPS), .INCLUDE_T805_FPU(0),
        .ACCURATE_INSTRUCTION_TIMING(ACCURATE_INSTRUCTION_TIMING),
        .SELF_TICK(0), .SYNC_TICK(0), .MEMORY_BACKEND(2),
        .SHIFT_ALGORITHM(0), .NORM_ALGORITHM(0), .BITCNT_ALGORITHM(0),
        .MOVE2D_ALGORITHM(0), .CRC_ALGORITHM(0),
        .MUL_ALGORITHM(0), .DIV_ALGORITHM(0)
    ) cpu (
        .clk_i(clk_i), .rst_i(rst_i), .tick_i(tick_us),
        .analyse_i(analyse_i), .errorin_i(errorin_i), .eventreq_i(1'b0),
        .eventack_o(), .eventwaiting_o(), .memory_init_hold_i(1'b0),
        .bootfromrom_i(1'b0), .errorpin_o(error_o), .error_o(),
        .tmr_step_o(), .timer_hi_o(), .timer_lo_o(), .halted_o(), .boot_done_o(),
        .ext_mem_req_o(), .ext_mem_addr_o(), .ext_mem_wr_o(),
        .ext_mem_wbe_o(), .ext_mem_wdata_o(),
        .ext_mem_ready_i(1'b0), .ext_mem_rdata_i(32'd0),
        .link0_in_d_i(host_tx_data), .link0_in_valid_i(host_tx_valid),
        .link0_in_ack_o(host_tx_ack), .link0_out_d_o(core_tx_data),
        .link0_out_valid_o(core_tx_valid), .link0_out_ack_i(core_tx_ack),
        .link1_in_d_i(8'd0), .link1_in_valid_i(1'b0), .link1_in_ack_o(),
        .link1_out_d_o(), .link1_out_valid_o(), .link1_out_ack_i(1'b0),
        .link2_in_d_i(8'd0), .link2_in_valid_i(1'b0), .link2_in_ack_o(),
        .link2_out_d_o(), .link2_out_valid_o(), .link2_out_ack_i(1'b0),
        .link3_in_d_i(8'd0), .link3_in_valid_i(1'b0), .link3_in_ack_o(),
        .link3_out_d_o(), .link3_out_valid_o(), .link3_out_ack_i(1'b0),
        .trace_valid_o(), .trace_pc_o(), .trace_fn_o(), .trace_op_o(),
        .trace_a_o(), .trace_b_o(), .trace_c_o(), .trace_wptr_o(),
        .fp_trace_valid_o(), .fp_complete_valid_o(),
        .fp_complete_pc_o(), .fp_complete_op_o(),
        .fp_trace_fa_o(), .fp_trace_fb_o(), .fp_trace_fc_o(),
        .fp_trace_double_o(), .fp_trace_round_o(), .fp_trace_error_o(),
        .fp_trace_wdesc_o(), .wr_valid_o(), .wr_copy_word_o(),
        .wr_addr_o(), .wr_data_o(), .wr_be_o(),
        .e_we_o(), .e_waddr_o(), .e_wdata_o(), .e_wbe_o()
    );
endmodule
`default_nettype wire
