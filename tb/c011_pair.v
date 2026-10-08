// c011_pair - two complete C011 adaptors cross-wired at the serial pins.
//
// Phase 5 integration support (lives in tb/, not the core RTL). Adaptor A is
// Mode 1 (peripheral) and adaptor B is Mode 2 (bus); their LinkOut/LinkIn
// pins are cross-connected, so a byte pushed into A's input port is framed
// and serialized on the wire, received and deserialized by B, and delivered
// to B's input data register - and vice versa. This proves the Mode 1 and
// Mode 2 front ends interoperate over one real Phase 4c bit-serial engine.

`default_nettype none

module c011_pair #(
    parameter integer CLKS_PER_BIT = 4,
    parameter integer OVERSAMPLE   = 4
)(
    input  wire       clk,
    input  wire       rst,

    // Mode 1 peripheral side (adaptor A)
    input  wire [7:0] i_d,
    input  wire       ivalid,
    output wire       iack,
    output wire [7:0] q_d,
    output wire       qvalid,
    input  wire       qack,

    // Mode 2 bus side (adaptor B)
    input  wire [7:0] d_i,
    output wire [7:0] d_o,
    output wire       d_oe,
    input  wire [1:0] rs,
    input  wire       rnotw,
    input  wire       cs_n,
    output wire       input_int,
    output wire       output_int
);

    wire a_so, b_so;

    // Adaptor A: Mode 1, serial output -> B's serial input.
    c011_serial #(
        .MODE         (1),
        .CLKS_PER_BIT (CLKS_PER_BIT),
        .OVERSAMPLE   (OVERSAMPLE)
    ) u_a (
        .clk_i          (clk),
        .rst_i          (rst),
        .i_d_i          (i_d),
        .ivalid_i       (ivalid),
        .iack_o         (iack),
        .q_d_o          (q_d),
        .qvalid_o       (qvalid),
        .qack_i         (qack),
        .d_i            (8'h00),
        .d_o            (),
        .d_oe           (),
        .rs_i           (2'b00),
        .rnotw_i        (1'b0),
        .cs_n_i         (1'b1),
        .input_int_o    (),
        .output_int_o   (),
        .ser_out_o      (a_so),
        .ser_in_i       (b_so)
    );

    // Adaptor B: Mode 2, serial output -> A's serial input.
    c011_serial #(
        .MODE         (2),
        .CLKS_PER_BIT (CLKS_PER_BIT),
        .OVERSAMPLE   (OVERSAMPLE)
    ) u_b (
        .clk_i          (clk),
        .rst_i          (rst),
        .i_d_i          (8'h00),
        .ivalid_i       (1'b0),
        .iack_o         (),
        .q_d_o          (),
        .qvalid_o       (),
        .qack_i         (1'b0),
        .d_i            (d_i),
        .d_o            (d_o),
        .d_oe           (d_oe),
        .rs_i           (rs),
        .rnotw_i        (rnotw),
        .cs_n_i         (cs_n),
        .input_int_o    (input_int),
        .output_int_o   (output_int),
        .ser_out_o      (b_so),
        .ser_in_i       (a_so)
    );

endmodule

`default_nettype wire
