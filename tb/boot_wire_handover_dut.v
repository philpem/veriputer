// Real engine plus four local/peer serializers. Hierarchical signals are
// observation only; stimulus uses public CPU, memory and host interfaces.
`default_nettype none
module boot_wire_handover_dut (
    input wire clk_i, rst_i,
    input wire boot_en_i, boot_rearm_i, step_i,
    output wire boot_done_o,
    input wire cmd_valid_i,
    input wire [2:0] cmd_hc_i, cmd_op_i,
    input wire [31:0] cmd_ptr_i, cmd_cnt_i,
    output wire cmd_done_o,
    output wire [2:0] cmd_reply_o,
    output wire mem_req_o, mem_wr_o,
    output wire [31:0] mem_addr_o, mem_wdata_o,
    output wire [3:0] mem_wbe_o,
    input wire mem_ready_i,
    input wire [31:0] mem_rdata_i,
    input wire [31:0] host_tx_data_i,
    input wire [3:0] host_tx_valid_i, host_rx_ack_i, serial_hold_i,
    output wire [3:0] host_tx_ack_o, host_rx_valid_o,
    output wire [31:0] host_rx_data_o,
    output wire [3:0] engine_tx_valid_o, engine_tx_ack_o,
    output wire [31:0] engine_tx_data_o,
    output wire [7:0] local_tx_state_o
);
    wire [7:0] out_data [0:3];
    wire [3:0] out_valid, out_ack, in_valid, in_ack;
    wire [7:0] in_data [0:3];
    wire [3:0] local_wire, peer_wire;
    assign engine_tx_valid_o = out_valid;
    assign engine_tx_ack_o = out_ack;
    genvar n;
    generate for (n=0; n<4; n=n+1) begin : g_serial
        assign engine_tx_data_o[8*n +: 8] = out_data[n];
        assign local_tx_state_o[2*n +: 2] = local_serial.tx_state;
        link_serial local_serial (
            .clk_i(clk_i && !serial_hold_i[n]), .rst_i(rst_i),
            .par_tx_d_i(out_data[n]), .par_tx_valid_i(out_valid[n]),
            .par_tx_ack_o(out_ack[n]), .par_rx_d_o(in_data[n]),
            .par_rx_valid_o(in_valid[n]), .par_rx_ack_i(in_ack[n]),
            .ser_out_o(local_wire[n]), .ser_in_i(peer_wire[n])
        );
        link_serial peer_serial (
            .clk_i(clk_i), .rst_i(rst_i),
            .par_tx_d_i(host_tx_data_i[8*n +: 8]),
            .par_tx_valid_i(host_tx_valid_i[n]),
            .par_tx_ack_o(host_tx_ack_o[n]),
            .par_rx_d_o(host_rx_data_o[8*n +: 8]),
            .par_rx_valid_o(host_rx_valid_o[n]),
            .par_rx_ack_i(host_rx_ack_i[n]),
            .ser_out_o(peer_wire[n]), .ser_in_i(local_wire[n])
        );
    end endgenerate
    link_engine engine (
        .clk_i(clk_i), .rst_i(rst_i), .analyse_i(1'b0),
        .cmd_valid_i(cmd_valid_i), .cmd_hc_i(cmd_hc_i), .cmd_op_i(cmd_op_i),
        .cmd_pri_i(32'd0), .cmd_ptr_i(cmd_ptr_i), .cmd_cnt_i(cmd_cnt_i),
        .cmd_done_o(cmd_done_o), .cmd_reply_o(cmd_reply_o),
        .step_i(step_i), .active_o(), .dma_idle_o(), .busy_o(),
        .boot_en_i(boot_en_i), .boot_rearm_i(boot_rearm_i),
        .boot_done_o(boot_done_o), .boot_wptr_o(), .boot_iptr_o(), .boot_link_o(),
        .pend0_valid_o(), .pend0_hc_o(), .pend0_tok_o(),
        .pend1_valid_o(), .pend1_hc_o(), .pend1_tok_o(),
        .reg_valid_i(1'b0), .reg_wr_i(1'b0), .reg_hc_i(3'd0),
        .reg_wbe_i(4'd0), .reg_wdata_i(32'd0), .reg_rdata_o(),
        .completion_hc_i(3'd0), .completion_rdata_o(),
        .core_reg_we_o(), .core_reg_addr_o(), .core_reg_wbe_o(),
        .core_reg_wdata_o(), .core_reg_rdata_i(32'd0),
        .cs_sel_i(3'd0), .cs_push_i(32'd0), .cs_we_i(1'b0), .cs_dbuff_o(),
        .mem_req_o(mem_req_o), .mem_addr_o(mem_addr_o), .mem_wr_o(mem_wr_o),
        .mem_wbe_o(mem_wbe_o), .mem_wdata_o(mem_wdata_o),
        .mem_ready_i(mem_ready_i), .mem_rdata_i(mem_rdata_i),
        .link0_out_d_o(out_data[0]), .link0_out_valid_o(out_valid[0]),
        .link0_out_ack_i(out_ack[0]), .link0_in_d_i(in_data[0]),
        .link0_in_valid_i(in_valid[0]), .link0_in_ack_o(in_ack[0]),
        .link1_out_d_o(out_data[1]), .link1_out_valid_o(out_valid[1]),
        .link1_out_ack_i(out_ack[1]), .link1_in_d_i(in_data[1]),
        .link1_in_valid_i(in_valid[1]), .link1_in_ack_o(in_ack[1]),
        .link2_out_d_o(out_data[2]), .link2_out_valid_o(out_valid[2]),
        .link2_out_ack_i(out_ack[2]), .link2_in_d_i(in_data[2]),
        .link2_in_valid_i(in_valid[2]), .link2_in_ack_o(in_ack[2]),
        .link3_out_d_o(out_data[3]), .link3_out_valid_o(out_valid[3]),
        .link3_out_ack_i(out_ack[3]), .link3_in_d_i(in_data[3]),
        .link3_in_valid_i(in_valid[3]), .link3_in_ack_o(in_ack[3])
    );
endmodule
`default_nettype wire
