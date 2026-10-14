// c012 - IMS C012 link adaptor clone (C012 == C011 Mode 2).
//
// Phase 5. The C012 is functionally the C011 in Mode 2: an Inmos serial link
// to microprocessor-bus adaptor (c011.pdf section 6). It is provided here as
// a thin pin wrapper over c011_serial #(.MODE(2)) that:
//   * turns the split D0-7 read/write port into the real bidirectional bus
//     (high-Z unless selected and reading -- c011.pdf section 6.1);
//   * accepts the LinkSpeed pin for pin fidelity. On the real part LinkSpeed
//     selects 10 or 20 Mbit/s statically (c011.pdf section 4); here the bit
//     rate is set at elaboration by CLKS_PER_BIT/OVERSAMPLE, so LinkSpeed is
//     sampled only at build time (F19).
//
// Verilog-2001; LowRISC style subset; synchronous active-high rst_i.

`default_nettype none

module c012 #(
    parameter integer CLKS_PER_BIT = 4,
    parameter integer OVERSAMPLE   = 4
)(
    input  wire       clk_i,
    input  wire       rst_i,

    // Mode 2 bus (c011.pdf table 2.3)
    inout  wire [7:0] d_io,        // D0-7: bidirectional data bus
    input  wire [1:0] rs_i,        // RS0-1
    input  wire       rnotw_i,     // RnotW
    input  wire       cs_n_i,      // notCS
    input  wire       link_speed_i,// LinkSpeed: 0 = 10 Mbit/s, 1 = 20 Mbit/s
    output wire       input_int_o,
    output wire       output_int_o,

    // Inmos serial link (c011.pdf section 4)
    output wire       ser_out_o,
    input  wire       ser_in_i
);

    wire [7:0] d_i;
    wire [7:0] d_o;
    wire       d_oe;

    // Bidirectional D0-7: driven only during a read cycle.
    assign d_io = d_oe ? d_o : 8'bz;
    assign d_i  = d_io;

    c011_serial #(
        .MODE         (2),
        .CLKS_PER_BIT (CLKS_PER_BIT),
        .OVERSAMPLE   (OVERSAMPLE)
    ) u_core (
        .clk_i          (clk_i),
        .rst_i          (rst_i),
        .i_d_i          (8'h00),
        .ivalid_i       (1'b0),
        .iack_o         (),
        .q_d_o          (),
        .qvalid_o       (),
        .qack_i         (1'b0),
        .d_i            (d_i),
        .d_o            (d_o),
        .d_oe           (d_oe),
        .rs_i           (rs_i),
        .rnotw_i        (rnotw_i),
        .cs_n_i         (cs_n_i),
        .input_int_o    (input_int_o),
        .output_int_o   (output_int_o),
        .ser_out_o      (ser_out_o),
        .ser_in_i       (ser_in_i)
    );

    // LinkSpeed is a static speed select on the real part (F19).
    /* verilator lint_off UNUSEDSIGNAL */
    wire _unused = &{1'b0, link_speed_i};
    /* verilator lint_on UNUSEDSIGNAL */

endmodule

`default_nettype wire
