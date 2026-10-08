// link_serial_pair - two link_serial instances cross-wired at the pins.
//
// Phase 4c gate support only (lives in tb/, not the core RTL): it joins A's
// serial output to B's serial input and vice versa, so the bit-level harness
// can exercise TX+RX together with no external modelling. The parallel sides
// of both instances are brought out for the engine-facing handshake.

`default_nettype none

module link_serial_pair #(
    parameter integer CLKS_PER_BIT = 4,
    parameter integer OVERSAMPLE   = 4
)(
    input  wire       clk,
    input  wire       rst,

    // engine side A
    input  wire [7:0] a_td,
    input  wire       a_tv,
    output wire       a_ta,
    output wire [7:0] a_rd,
    output wire       a_rv,
    input  wire       a_ra,

    // engine side B
    input  wire [7:0] b_td,
    input  wire       b_tv,
    output wire       b_ta,
    output wire [7:0] b_rd,
    output wire       b_rv,
    input  wire       b_ra,

    // observation points
    output wire       a_so,
    output wire       b_so
);

    wire a_to_b = a_so;
    wire b_to_a = b_so;

    link_serial #(
        .CLKS_PER_BIT (CLKS_PER_BIT),
        .OVERSAMPLE   (OVERSAMPLE)
    ) u_a (
        .clk_i          (clk),
        .rst_i          (rst),
        .par_tx_d_i     (a_td),
        .par_tx_valid_i (a_tv),
        .par_tx_ack_o   (a_ta),
        .par_rx_d_o     (a_rd),
        .par_rx_valid_o (a_rv),
        .par_rx_ack_i   (a_ra),
        .ser_out_o      (a_so),
        .ser_in_i       (b_to_a)
    );

    link_serial #(
        .CLKS_PER_BIT (CLKS_PER_BIT),
        .OVERSAMPLE   (OVERSAMPLE)
    ) u_b (
        .clk_i          (clk),
        .rst_i          (rst),
        .par_tx_d_i     (b_td),
        .par_tx_valid_i (b_tv),
        .par_tx_ack_o   (b_ta),
        .par_rx_d_o     (b_rd),
        .par_rx_valid_o (b_rv),
        .par_rx_ack_i   (b_ra),
        .ser_out_o      (b_so),
        .ser_in_i       (a_to_b)
    );

endmodule

`default_nettype wire
