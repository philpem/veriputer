// Focused boot producer retirement fixture; no CPU or shared engine state.
`default_nettype none
module boot_serial_retirement_dut #(
    parameter integer SERIAL = 0,
    parameter integer CLKS_PER_BIT = 4,
    parameter integer OVERSAMPLE = 4
)(
    input wire clk, rst,
    input wire [7:0] host_td,
    input wire host_tv,
    output wire host_ta,
    output wire [7:0] host_rd,
    output wire host_rv,
    input wire host_ra, normal_ack,
    output wire [7:0] boot_td, boot_rd,
    output wire boot_tv, boot_ta, boot_rv, boot_ra,
    output wire boot_done,
    output wire [31:0] boot_wptr,
    output wire mem_req, mem_wr,
    output wire [31:0] mem_addr, mem_data,
    output wire [3:0] mem_be,
    output wire host_so, boot_so
);
    wire rx_ack = boot_done ? normal_ack : boot_ra;
    wire [31:0] read_word = (mem_addr == 32'h80000f00) ?
                            32'he14b962d : 32'h37c8a05f;
    generate
        if (SERIAL != 0) begin : g_serial
            link_serial #(.CLKS_PER_BIT(CLKS_PER_BIT), .OVERSAMPLE(OVERSAMPLE)) host (
                .clk_i(clk), .rst_i(rst), .par_tx_d_i(host_td),
                .par_tx_valid_i(host_tv), .par_tx_ack_o(host_ta),
                .par_rx_d_o(host_rd), .par_rx_valid_o(host_rv),
                .par_rx_ack_i(host_ra), .ser_out_o(host_so), .ser_in_i(boot_so)
            );
            link_serial #(.CLKS_PER_BIT(CLKS_PER_BIT), .OVERSAMPLE(OVERSAMPLE)) device (
                .clk_i(clk), .rst_i(rst), .par_tx_d_i(boot_td),
                .par_tx_valid_i(boot_tv), .par_tx_ack_o(boot_ta),
                .par_rx_d_o(boot_rd), .par_rx_valid_o(boot_rv),
                .par_rx_ack_i(rx_ack), .ser_out_o(boot_so), .ser_in_i(host_so)
            );
        end else begin : g_parallel
            assign boot_rd = host_td;
            assign boot_rv = host_tv;
            assign host_ta = rx_ack;
            assign host_rd = boot_td;
            assign host_rv = boot_tv;
            assign boot_ta = host_ra;
            assign host_so = 1'b0;
            assign boot_so = 1'b0;
        end
    endgenerate
    link_boot boot (
        .clk_i(clk), .rst_i(rst), .boot_en_i(1'b1), .boot_rearm_i(1'b0),
        .boot_done_o(boot_done), .boot_wptr_o(boot_wptr),
        .boot_iptr_o(), .boot_link_o(),
        .in_d0_i(boot_rd), .in_valid0_i(boot_rv), .in_ack0_o(boot_ra),
        .in_d1_i(8'h0), .in_valid1_i(1'b0), .in_ack1_o(),
        .in_d2_i(8'h0), .in_valid2_i(1'b0), .in_ack2_o(),
        .in_d3_i(8'h0), .in_valid3_i(1'b0), .in_ack3_o(),
        .out_d0_o(boot_td), .out_valid0_o(boot_tv), .out_ack0_i(boot_ta),
        .out_d1_o(), .out_valid1_o(), .out_ack1_i(1'b0),
        .out_d2_o(), .out_valid2_o(), .out_ack2_i(1'b0),
        .out_d3_o(), .out_valid3_o(), .out_ack3_i(1'b0),
        .mem_req_o(mem_req), .mem_addr_o(mem_addr), .mem_wr_o(mem_wr),
        .mem_wbe_o(mem_be), .mem_wdata_o(mem_data),
        .mem_ready_i(1'b1), .mem_rdata_i(read_word),
        .ret_valid_o(), .ret_d_o(), .ret_ack_i(4'h0), .port_rx_busy_i(4'h0)
    );
endmodule
`default_nettype wire
