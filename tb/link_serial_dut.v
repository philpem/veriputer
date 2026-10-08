// link_serial_dut - thin test wrapper exposing link_serial with the short
// port names used by tb/tb_link_serial.cpp (test support only).

`default_nettype none

module link_serial_dut #(
    parameter integer CLKS_PER_BIT = 4,
    parameter integer OVERSAMPLE   = 4
)(
    input  wire       clk,
    input  wire       rst,

    // observation / stimulus
    input  wire       si,
    output wire       so,

    // parallel TX (engine side)
    input  wire [7:0] td,
    input  wire       tv,
    output wire       ta,

    // parallel RX (engine side)
    output wire [7:0] rd,
    output wire       rv,
    input  wire       ra
);

    link_serial #(
        .CLKS_PER_BIT (CLKS_PER_BIT),
        .OVERSAMPLE   (OVERSAMPLE)
    ) u (
        .clk_i          (clk),
        .rst_i          (rst),
        .par_tx_d_i     (td),
        .par_tx_valid_i (tv),
        .par_tx_ack_o   (ta),
        .par_rx_d_o     (rd),
        .par_rx_valid_o (rv),
        .par_rx_ack_i   (ra),
        .ser_out_o      (so),
        .ser_in_i       (si)
    );

endmodule

`default_nettype wire
