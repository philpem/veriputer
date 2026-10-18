// C012-compatible register interface to a T425 parallel byte link.
// Reuse the C011 Mode 2 register semantics (C012 datasheet sections 5.1-5.8).
// There is no serial framing or link-rate divider. All ports share clk_i;
// reset this adaptor and its peer together to discard outstanding transfers.
// The host bus must meet the sampled timing contract of c011_mode2.
//
// Unlike the serializer's pulse input, a core lane requires data and valid
// held until ACK. Inbound ACK waits for the host read to end: otherwise a
// fast peer could replace in_data while the host still samples the bus.
// Verilog-2001; synchronous active-high reset.
`default_nettype none

module c012_parallel (
    input  wire       clk_i,
    input  wire       rst_i,
    input  wire [7:0] d_i,
    output wire [7:0] d_o,
    output wire       d_oe,
    input  wire [1:0] rs_i,
    input  wire       rnotw_i,
    input  wire       cs_n_i,
    output wire       input_int_o,
    output wire       output_int_o,

    output reg  [7:0] lnk_tx_d_o,
    output reg        lnk_tx_valid_o,
    input  wire       lnk_tx_ack_i,
    input  wire [7:0] lnk_rx_d_i,
    input  wire       lnk_rx_valid_i,
    output reg        lnk_rx_ack_o
);
    wire [7:0] tx_data;
    wire tx_pulse;
    wire read_ack;
    wire tx_done = lnk_tx_valid_o && lnk_tx_ack_i;
    reg read_ack_pending;
    // Boot peek replies may keep valid high and advance data on each ACK.
    // Give the edge-triggered register front end a low interval while the
    // consumed byte retires. On the edge sampling our physical ACK the peer
    // advances data (or drops valid); the next byte can then raise this view.
    wire rx_offer = lnk_rx_valid_i &&
                    !(read_ack || read_ack_pending || lnk_rx_ack_o);

    c011_mode2 u_registers (
        .clk_i(clk_i),
        .rst_i(rst_i),
        .d_i(d_i),
        .d_o(d_o),
        .d_oe(d_oe),
        .rs_i(rs_i),
        .rnotw_i(rnotw_i),
        .cs_n_i(cs_n_i),
        .input_int_o(input_int_o),
        .output_int_o(output_int_o),
        .lnk_tx_d_o(tx_data),
        .lnk_tx_valid_o(tx_pulse),
        .lnk_tx_ack_i(tx_done),
        .lnk_rx_d_i(lnk_rx_d_i),
        .lnk_rx_valid_i(rx_offer),
        .lnk_rx_ack_o(read_ack)
    );

    always @(posedge clk_i) begin
        if (rst_i) begin
            lnk_tx_d_o <= 8'h00;
            lnk_tx_valid_o <= 1'b0;
            lnk_rx_ack_o <= 1'b0;
            read_ack_pending <= 1'b0;
        end else begin
            if (tx_done) lnk_tx_valid_o <= 1'b0;
            if (tx_pulse) begin
                lnk_tx_d_o <= tx_data;
                lnk_tx_valid_o <= 1'b1;
            end

            lnk_rx_ack_o <= 1'b0;
            if (read_ack) read_ack_pending <= 1'b1;
            if ((read_ack_pending || read_ack) && cs_n_i) begin
                lnk_rx_ack_o <= 1'b1;
                read_ack_pending <= 1'b0;
            end
        end
    end
endmodule

`default_nettype wire
