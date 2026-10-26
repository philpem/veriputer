`default_nettype none
module boot_handover_dut (
    input  wire        clk_i,
    input  wire        rst_i,


    input  wire        cmd_valid_i,
    input  wire [2:0]  cmd_hc_i,
    input  wire [2:0]  cmd_op_i,

    input  wire [31:0] cmd_pri_i,
    input  wire [31:0] cmd_ptr_i,
    input  wire [31:0] cmd_cnt_i,
    output wire        cmd_done_o,
    output wire  [2:0]  cmd_reply_o,


    input  wire        step_i,
    output wire        active_o,
    output wire        busy_o,





    input  wire        boot_en_i,


    input  wire        boot_rearm_i,
    output wire        boot_done_o,
    output wire [31:0] boot_wptr_o,
    output wire [31:0] boot_iptr_o,
    output wire [1:0]  boot_link_o,


    output wire        pend0_valid_o,
    output wire [2:0]  pend0_hc_o,
    output wire [2:0]  pend0_tok_o,
    output wire        pend1_valid_o,
    output wire [2:0]  pend1_hc_o,
    output wire [2:0]  pend1_tok_o,





    input  wire        reg_valid_i,
    input  wire        reg_wr_i,
    input  wire [2:0]  reg_hc_i,
    input  wire [31:0] reg_wdata_i,
    input  wire [3:0]  reg_wbe_i,
    output wire [31:0] reg_rdata_o,


    output wire        core_reg_we_o,
    output wire [31:0] core_reg_addr_o,
    output wire [3:0]  core_reg_wbe_o,
    output wire [31:0] core_reg_wdata_o,
    input  wire [31:0] core_reg_rdata_i,




    input  wire [2:0]  cs_sel_i,
    input  wire [31:0] cs_push_i,
    input  wire        cs_we_i,
    output wire [31:0] cs_dbuff_o,




    output wire        mem_req_o,
    output wire [31:0] mem_addr_o,
    output wire        mem_wr_o,
    output wire [3:0]  mem_wbe_o,
    output wire [31:0] mem_wdata_o,
    input  wire        mem_ready_i,
    input  wire [31:0] mem_rdata_i,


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
    output wire        link3_in_ack_o,
    output wire owner_o,
    output wire [3:0] buffered_o, retained_o, boot_retained_o,
    output wire [3:0] send_retire_o, cons_retire_o
);
link_engine u (
    .clk_i(clk_i),
    .analyse_i(1'b0),
    .rst_i(rst_i),
    .cmd_valid_i(cmd_valid_i),
    .cmd_hc_i(cmd_hc_i),
    .cmd_op_i(cmd_op_i),
    .cmd_pri_i(cmd_pri_i),
    .cmd_ptr_i(cmd_ptr_i),
    .cmd_cnt_i(cmd_cnt_i),
    .cmd_done_o(cmd_done_o),
    .cmd_reply_o(cmd_reply_o),
    .step_i(step_i),
    .active_o(active_o),
    .dma_idle_o(),
    .busy_o(busy_o),
    .boot_en_i(boot_en_i),
    .boot_rearm_i(boot_rearm_i),
    .boot_done_o(boot_done_o),
    .boot_wptr_o(boot_wptr_o),
    .boot_iptr_o(boot_iptr_o),
    .boot_link_o(boot_link_o),
    .pend0_valid_o(pend0_valid_o),
    .pend0_hc_o(pend0_hc_o),
    .pend0_tok_o(pend0_tok_o),
    .pend1_valid_o(pend1_valid_o),
    .pend1_hc_o(pend1_hc_o),
    .pend1_tok_o(pend1_tok_o),
    .reg_valid_i(reg_valid_i),
    .reg_wr_i(reg_wr_i),
    .reg_hc_i(reg_hc_i),
    .reg_wdata_i(reg_wdata_i),
`ifdef LINK_BYTE_ENABLE
    .reg_wbe_i(reg_wbe_i),
`endif
    .reg_rdata_o(reg_rdata_o),
    .completion_hc_i(reg_hc_i), .completion_rdata_o(),
    .core_reg_we_o(core_reg_we_o),
    .core_reg_addr_o(core_reg_addr_o),
    .core_reg_wbe_o(core_reg_wbe_o),
    .core_reg_wdata_o(core_reg_wdata_o),
    .core_reg_rdata_i(core_reg_rdata_i),
    .cs_sel_i(cs_sel_i),
    .cs_push_i(cs_push_i),
    .cs_we_i(cs_we_i),
    .cs_dbuff_o(cs_dbuff_o),
    .mem_req_o(mem_req_o),
    .mem_addr_o(mem_addr_o),
    .mem_wr_o(mem_wr_o),
    .mem_wbe_o(mem_wbe_o),
    .mem_wdata_o(mem_wdata_o),
    .mem_ready_i(mem_ready_i),
    .mem_rdata_i(mem_rdata_i),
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
// Observation only: tests drive exclusively the public engine interface.
    assign owner_o = u.boot_active;
    assign buffered_o = u.lp_rx_busy;
    assign retained_o = {u.g_link[3].u_port.i_bootret,
                         u.g_link[2].u_port.i_bootret,
                         u.g_link[1].u_port.i_bootret,
                         u.g_link[0].u_port.i_bootret};
    assign boot_retained_o = u.boot_ret_valid;
    assign send_retire_o = u.lp_send_grant;
    assign cons_retire_o = u.lp_cons_grant;
endmodule
`default_nettype wire
