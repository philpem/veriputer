// c011_serial - complete IMS C011 link adaptor: front end + bit-serial engine.
//
// Phase 5. This is the single design that covers both C011 modes by
// elaboration: `MODE = 1` instantiates c011_mode1 (peripheral interface) and
// `MODE = 2` instantiates c011_mode2 (bus interface). The Phase 4c
// `link_serial` serializer is reused unchanged as the Inmos bit-serial
// engine, shared by both modes.
//
// Mode selection is a static pin on the real part and "the mode of operation
// must not be changed dynamically" (c011.pdf section 3.4), so it is an
// elaboration parameter, not a runtime signal (mission directive; a runtime
// switch is deliberately not built). Link speed is likewise an elaboration
// choice via CLKS_PER_BIT/OVERSAMPLE (F19).
//
// The unused mode's pins are tied off so the module elaborates cleanly for
// either setting; a caller instantiates it with the pins its mode needs.

`default_nettype none

module c011_serial #(
    parameter integer MODE         = 2,   // 1 = peripheral, 2 = bus
    parameter integer CLKS_PER_BIT = 4,   // reference clocks per link bit
    parameter integer OVERSAMPLE   = 4
)(
    input  wire       clk_i,
    input  wire       rst_i,

    // Mode 1 pins (c011.pdf table 2.2); unused when MODE = 2
    input  wire [7:0] i_d_i,
    input  wire       ivalid_i,
    output wire       iack_o,
    output wire [7:0] q_d_o,
    output wire       qvalid_o,
    input  wire       qack_i,

    // Mode 2 pins (c011.pdf table 2.3); unused when MODE = 1
    input  wire [7:0] d_i,
    output wire [7:0] d_o,
    output wire       d_oe,
    input  wire [1:0] rs_i,
    input  wire       rnotw_i,
    input  wire       cs_n_i,
    output wire       input_int_o,
    output wire       output_int_o,

    // Inmos serial link (c011.pdf section 4)
    output wire       ser_out_o,
    input  wire       ser_in_i
);

    // ------------------------------------------------------------------
    // shared parallel link lane between the front end and the serializer
    // ------------------------------------------------------------------
    wire [7:0] lnk_tx_d;
    wire       lnk_tx_valid;
    wire       lnk_tx_ack;
    wire [7:0] lnk_rx_d;
    wire       lnk_rx_valid;
    wire       lnk_rx_ack;

    link_serial #(
        .CLKS_PER_BIT (CLKS_PER_BIT),
        .OVERSAMPLE   (OVERSAMPLE)
    ) u_serial (
        .clk_i          (clk_i),
        .rst_i          (rst_i),
        .par_tx_d_i     (lnk_tx_d),
        .par_tx_valid_i (lnk_tx_valid),
        .par_tx_ack_o   (lnk_tx_ack),
        .par_rx_d_o     (lnk_rx_d),
        .par_rx_valid_o (lnk_rx_valid),
        .par_rx_ack_i   (lnk_rx_ack),
        .ser_out_o      (ser_out_o),
        .ser_in_i       (ser_in_i)
    );

    generate
        if (MODE == 1) begin : g_mode1
            c011_mode1 u_fe (
                .clk_i          (clk_i),
                .rst_i          (rst_i),
                .i_d_i          (i_d_i),
                .ivalid_i       (ivalid_i),
                .iack_o         (iack_o),
                .q_d_o          (q_d_o),
                .qvalid_o       (qvalid_o),
                .qack_i         (qack_i),
                .lnk_tx_d_o     (lnk_tx_d),
                .lnk_tx_valid_o (lnk_tx_valid),
                .lnk_tx_ack_i   (lnk_tx_ack),
                .lnk_rx_d_i     (lnk_rx_d),
                .lnk_rx_valid_i (lnk_rx_valid),
                .lnk_rx_ack_o   (lnk_rx_ack)
            );
            // Mode 2 pins are not driven in Mode 1.
            assign d_o         = 8'h00;
            assign d_oe        = 1'b0;
            assign input_int_o = 1'b0;
            assign output_int_o = 1'b0;
        end else begin : g_mode2
            c011_mode2 u_fe (
                .clk_i          (clk_i),
                .rst_i          (rst_i),
                .d_i            (d_i),
                .d_o            (d_o),
                .d_oe           (d_oe),
                .rs_i           (rs_i),
                .rnotw_i        (rnotw_i),
                .cs_n_i         (cs_n_i),
                .input_int_o    (input_int_o),
                .output_int_o   (output_int_o),
                .lnk_tx_d_o     (lnk_tx_d),
                .lnk_tx_valid_o (lnk_tx_valid),
                .lnk_tx_ack_i   (lnk_tx_ack),
                .lnk_rx_d_i     (lnk_rx_d),
                .lnk_rx_valid_i (lnk_rx_valid),
                .lnk_rx_ack_o   (lnk_rx_ack)
            );
            // Mode 1 pins are not driven in Mode 2.
            assign iack_o   = 1'b0;
            assign q_d_o    = 8'h00;
            assign qvalid_o = 1'b0;
        end
    endgenerate

    // Keep the stage-1 lint clean: the unused mode's inputs are intentionally
    // unconnected. Referencing them here suppresses the unused-signal warning
    // without changing behaviour.
    /* verilator lint_off UNUSEDSIGNAL */
    wire _unused = &{1'b0, i_d_i, ivalid_i, qack_i, d_i, rs_i, rnotw_i, cs_n_i};
    /* verilator lint_on UNUSEDSIGNAL */

endmodule

`default_nettype wire
