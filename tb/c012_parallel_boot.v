// Integration fixture: only the C012 register bus is visible to the host.
`default_nettype none
module c012_parallel_boot (
    input wire clk_i,
    input wire rst_i,
    input wire [7:0] d_i,
    output wire [7:0] d_o,
    output wire d_oe,
    input wire [1:0] rs_i,
    input wire rnotw_i,
    input wire cs_n_i,
    output wire input_int_o,
    output wire output_int_o,
    input wire load_en_i,
    input wire [9:0] load_widx_i,
    input wire [31:0] load_data_i,
    output wire boot_done_o,
    output wire trace_valid_o,
    output wire [31:0] trace_pc_o,
    output wire wr_valid_o,
    output wire [31:0] wr_addr_o,
    output wire [31:0] wr_data_o,
    output wire [3:0] wr_be_o,
    output wire error_o
);
    wire [7:0] host_tx, core_tx;
    wire host_valid, core_valid, host_ack, core_ack;

    c012_parallel host (
        .clk_i(clk_i), .rst_i(rst_i),
        .d_i(d_i), .d_o(d_o), .d_oe(d_oe),
        .rs_i(rs_i), .rnotw_i(rnotw_i), .cs_n_i(cs_n_i),
        .input_int_o(input_int_o), .output_int_o(output_int_o),
        .lnk_tx_d_o(host_tx), .lnk_tx_valid_o(host_valid),
        .lnk_tx_ack_i(host_ack), .lnk_rx_d_i(core_tx),
        .lnk_rx_valid_i(core_valid), .lnk_rx_ack_o(core_ack)
    );

    t425_top core (
        .clk_i(clk_i), .rst_i(rst_i), .analyse_i(1'b0),
        .memory_init_hold_i(1'b0), .boot_iptr_i(32'h8000_0070),
        .boot_en_i(1'b1), .tick_i(1'b0),
        .load_en_i(load_en_i), .load_widx_i(load_widx_i),
        .load_data_i(load_data_i), .boot_done_o(boot_done_o),
        .trace_valid_o(trace_valid_o), .trace_pc_o(trace_pc_o),
        .wr_valid_o(wr_valid_o), .wr_addr_o(wr_addr_o),
        .wr_data_o(wr_data_o), .wr_be_o(wr_be_o), .error_o(error_o),
        .link0_out_d_o(core_tx), .link0_out_valid_o(core_valid),
        .link0_out_ack_i(core_ack), .link0_in_d_i(host_tx),
        .link0_in_valid_i(host_valid), .link0_in_ack_o(host_ack),
        .link1_out_ack_i(1'b0), .link1_in_d_i(8'b0), .link1_in_valid_i(1'b0),
        .link2_out_ack_i(1'b0), .link2_in_d_i(8'b0), .link2_in_valid_i(1'b0),
        .link3_out_ack_i(1'b0), .link3_in_d_i(8'b0), .link3_in_valid_i(1'b0)
    );
endmodule
`default_nettype wire
