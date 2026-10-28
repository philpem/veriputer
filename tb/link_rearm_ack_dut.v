// Parallel handover fixture: a real boot receiver acknowledges the selected
// output combinationally. All stimulus and scoreboards use public interfaces.
`default_nettype none
module link_rearm_ack_dut (
    input wire clk_i, rst_i,
    input wire [1:0] link_i,
    input wire rearm_i, step_i, peer_en_i,
    input wire cmd_valid_i,
    input wire [31:0] cmd_ptr_i,
    output wire cmd_done_o,
    output wire mem_req_o,
    output wire [31:0] mem_addr_o,
    input wire [31:0] mem_rdata_i,
    output wire tx_valid_o, tx_ack_o,
    output wire [7:0] tx_data_o,
    output wire peer_mem_req_o, peer_mem_wr_o, peer_done_o,
    output wire [31:0] peer_mem_addr_o, peer_mem_wdata_o,
    output wire [3:0] peer_mem_wbe_o
);
    wire [7:0] out_data [0:3];
    wire [3:0] out_valid;
    wire [3:0] out_ack = {3'd0, tx_ack_o} << link_i;
    assign tx_data_o = out_data[link_i];
    assign tx_valid_o = out_valid[link_i];

    link_engine engine (
        .clk_i(clk_i), .rst_i(rst_i), .analyse_i(1'b0),
        .cmd_valid_i(cmd_valid_i), .cmd_hc_i({1'b0, link_i}), .cmd_op_i(3'd1),
        .cmd_pri_i(32'd0), .cmd_ptr_i(cmd_ptr_i), .cmd_cnt_i(32'd1),
        .cmd_done_o(cmd_done_o), .cmd_reply_o(),
        .step_i(step_i), .active_o(), .dma_idle_o(), .busy_o(),
        .boot_en_i(1'b0), .boot_rearm_i(rearm_i),
        .boot_done_o(), .boot_wptr_o(), .boot_iptr_o(), .boot_link_o(),
        .pend0_valid_o(), .pend0_hc_o(), .pend0_tok_o(),
        .pend1_valid_o(), .pend1_hc_o(), .pend1_tok_o(),
        .reg_valid_i(1'b0), .reg_wr_i(1'b0), .reg_hc_i(3'd0),
        .reg_wbe_i(4'd0), .reg_wdata_i(32'd0), .reg_rdata_o(),
        .completion_hc_i(3'd0), .completion_rdata_o(),
        .core_reg_we_o(), .core_reg_addr_o(), .core_reg_wbe_o(),
        .core_reg_wdata_o(), .core_reg_rdata_i(32'd0),
        .cs_sel_i(3'd0), .cs_push_i(32'd0), .cs_we_i(1'b0), .cs_dbuff_o(),
        .mem_req_o(mem_req_o), .mem_addr_o(mem_addr_o), .mem_wr_o(),
        .mem_wbe_o(), .mem_wdata_o(), .mem_ready_i(1'b1),
        .mem_rdata_i(mem_rdata_i),
        .link0_out_d_o(out_data[0]), .link0_out_valid_o(out_valid[0]),
        .link0_out_ack_i(out_ack[0]), .link0_in_d_i(8'd0),
        .link0_in_valid_i(1'b0), .link0_in_ack_o(),
        .link1_out_d_o(out_data[1]), .link1_out_valid_o(out_valid[1]),
        .link1_out_ack_i(out_ack[1]), .link1_in_d_i(8'd0),
        .link1_in_valid_i(1'b0), .link1_in_ack_o(),
        .link2_out_d_o(out_data[2]), .link2_out_valid_o(out_valid[2]),
        .link2_out_ack_i(out_ack[2]), .link2_in_d_i(8'd0),
        .link2_in_valid_i(1'b0), .link2_in_ack_o(),
        .link3_out_d_o(out_data[3]), .link3_out_valid_o(out_valid[3]),
        .link3_out_ack_i(out_ack[3]), .link3_in_d_i(8'd0),
        .link3_in_valid_i(1'b0), .link3_in_ack_o()
    );

    // Boot enable can withhold ACK until after handover. Once enabled the
    // peer consumes control=2 followed by two payload bytes and writes them
    // through its public memory port, independently checking byte ownership.
    link_boot peer (
        .clk_i(clk_i), .rst_i(rst_i), .boot_en_i(peer_en_i),
        .boot_rearm_i(1'b0), .boot_done_o(peer_done_o), .boot_wptr_o(),
        .boot_iptr_o(), .boot_link_o(),
        .in_d0_i(tx_data_o), .in_valid0_i(tx_valid_o), .in_ack0_o(tx_ack_o),
        .in_d1_i(8'd0), .in_valid1_i(1'b0), .in_ack1_o(),
        .in_d2_i(8'd0), .in_valid2_i(1'b0), .in_ack2_o(),
        .in_d3_i(8'd0), .in_valid3_i(1'b0), .in_ack3_o(),
        .out_d0_o(), .out_valid0_o(), .out_ack0_i(1'b0),
        .out_d1_o(), .out_valid1_o(), .out_ack1_i(1'b0),
        .out_d2_o(), .out_valid2_o(), .out_ack2_i(1'b0),
        .out_d3_o(), .out_valid3_o(), .out_ack3_i(1'b0),
        .mem_req_o(peer_mem_req_o), .mem_addr_o(peer_mem_addr_o),
        .mem_wr_o(peer_mem_wr_o), .mem_wbe_o(peer_mem_wbe_o),
        .mem_wdata_o(peer_mem_wdata_o), .mem_ready_i(1'b1), .mem_rdata_i(32'd0),
        .ret_valid_o(), .ret_d_o(), .ret_ack_i(4'd0), .port_rx_busy_i(4'd0)
    );
endmodule
`default_nettype wire
