`default_nettype none
module link_port_dut (
    input  wire        clk_i,
    input  wire        rst_i,



    input  wire        cmd_valid_i,
    input  wire        cmd_out_i,
    input  wire [2:0]  cmd_op_i,

    input  wire [31:0] cmd_pri_i,
    input  wire [31:0] cmd_ptr_i,
    input  wire [31:0] cmd_cnt_i,
    output wire         cmd_done_o,
    output wire  [2:0]  cmd_reply_o,


    output wire [2:0]  hc_out_o,
    output wire [2:0]  hc_in_o,


    input  wire        step_i,
    input  wire        boot_active_i,
    output wire        active_o,
    output wire        busy_o,
    output wire        rx_busy_o,



    output wire        send_req_o,
    output wire [31:0] send_ptr_o,
    input  wire        send_start_i,
    input  wire        cons_start_i,
    input  wire        send_grant_i,
    input  wire [31:0] ram_rdata_i,


    output wire        cons_req_o,
    input  wire        cons_grant_i,
    output wire [31:0] cons_waddr_o,
    output wire [3:0]  cons_wbe_o,
    output wire [31:0] cons_wdata_o,


    output wire        out_evt_valid_o,
    output wire [2:0]  out_evt_o,
    output wire        out_evt_pri0_o,
    output wire        in_evt_valid_o,
    output wire [2:0]  in_evt_o,
    output wire        in_evt_pri0_o,


    input  wire [7:0]  in_d_i,
    input  wire        in_valid_i,
    output wire        in_ack_o,
    output wire [7:0]  out_d_o,
    output wire        out_valid_o,
    input  wire        out_ack_i,





    input  wire        boot_ret_valid_i,
    input  wire [7:0]  boot_ret_d_i,
    output wire        boot_ret_ack_o,








    input  wire [2:0]  cs_sel_i,
    input  wire [31:0] cs_push_i,
    input  wire        cs_we_i,
    output wire [31:0] cs_dbuff_o
);
link_port u (
    .clk_i(clk_i),
    .rst_i(rst_i),
    .cmd_valid_i(cmd_valid_i),
    .cmd_out_i(cmd_out_i),
    .cmd_op_i(cmd_op_i),
    .cmd_pri_i(cmd_pri_i),
    .cmd_ptr_i(cmd_ptr_i),
    .cmd_cnt_i(cmd_cnt_i),
    .cmd_done_o(cmd_done_o),
    .cmd_reply_o(cmd_reply_o),
    .hc_out_o(hc_out_o),
    .hc_in_o(hc_in_o),
    .step_i(step_i),
    .handover_i(1'b0),
    .boot_active_i(boot_active_i),
    .active_o(active_o),
    .busy_o(busy_o),
    .rx_busy_o(rx_busy_o),
    .send_req_o(send_req_o),
    .send_ptr_o(send_ptr_o),
`ifdef LINK_DMA_CAPTURE
    .send_start_i(send_start_i),
    .cons_start_i(cons_start_i),
`endif
    .send_grant_i(send_grant_i),
    .ram_rdata_i(ram_rdata_i),
    .cons_req_o(cons_req_o),
    .cons_grant_i(cons_grant_i),
    .cons_waddr_o(cons_waddr_o),
    .cons_wbe_o(cons_wbe_o),
    .cons_wdata_o(cons_wdata_o),
    .out_evt_valid_o(out_evt_valid_o),
    .out_evt_o(out_evt_o),
    .out_evt_pri0_o(out_evt_pri0_o),
    .in_evt_valid_o(in_evt_valid_o),
    .in_evt_o(in_evt_o),
    .in_evt_pri0_o(in_evt_pri0_o),
    .in_d_i(in_d_i),
    .in_valid_i(in_valid_i),
    .in_ack_o(in_ack_o),
    .out_d_o(out_d_o),
    .out_valid_o(out_valid_o),
    .out_ack_i(out_ack_i),
    .boot_ret_valid_i(boot_ret_valid_i),
    .boot_ret_d_i(boot_ret_d_i),
    .boot_ret_ack_o(boot_ret_ack_o),
    .cs_sel_i(cs_sel_i),
    .cs_push_i(cs_push_i),
    .cs_we_i(cs_we_i),
    .cs_dbuff_o(cs_dbuff_o)
);
endmodule
`default_nettype wire
