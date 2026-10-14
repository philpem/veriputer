// c011_mode2 - IMS C011 link adaptor, Mode 2 (microprocessor bus interface).
//
// Phase 5. In Mode 2 the C011 presents a memory-mapped register file on a
// byte-wide bidirectional bus with two interrupt outputs (c011.pdf section 6,
// tables 2.3/6.1). Mode 2 is selected on the real part by SeparateIQ = GND
// (section 3.4); the link speed is then set by the LinkSpeed pin (10 Mbit/s
// when low, 20 Mbit/s when high). Mode is static; there is no runtime select.
// The C012 is functionally C011 Mode 2, so this module is also the register
// front end of the C012 (see c012.v).
//
// This module is the *register front end only*: it drives/consumes the
// core's parallel link lane and is wrapped by c011_serial.v, which adds the
// Phase 4c `link_serial` bit-serial engine.
//
// Register selection (c011.pdf table 6.1). RS0-1 and RnotW are valid before
// notCS goes low and are latched by notCS falling (section 6.4). Data on
// D0-7 is written into the adaptor on the rising edge of notCS (section 6.2);
// on a read the addressed register appears on D0-7 while notCS is low and
// RnotW is high (section 6.1).
//
//   RS1 RS0 RnotW  Register
//    0   0    1    Read data          (input data register, read-only)
//    0   0    0    Invalid
//    0   1    1    Invalid
//    0   1    0    Write data         (output data register, write-only)
//    1   0    1    Read input status
//    1   0    0    Write input status
//    1   1    1    Read output status
//    1   1    0    Write output status
//
// Input status (section 6.4.2, figure 6.3): bit0 data-present, bit1
// interrupt-enable. A received DATA packet sets data-present; reading the
// input data register clears it and transmits an acknowledge frame; Reset
// also clears it. "When writing to this register, the data present bit must
// be written as zero" -- the hardware leaves the internal flag untouched and
// only updates the interrupt enable (F19).
//
// Output status (section 6.4.4, figure 6.4): bit0 output-ready (set when the
// output buffer is empty AND a link acknowledge has been received; cleared by
// writing the data output register; set high by Reset), bit1 interrupt-enable.
//
// InputInt = data-present & input-enable (section 6.5); OutputInt =
// output-ready & output-enable (section 6.6).
//
// Verilog-2001; LowRISC style subset; synchronous active-high rst_i.

`default_nettype none

module c011_mode2 (
    input  wire       clk_i,
    input  wire       rst_i,

    // Mode 2 bus (c011.pdf table 2.3)
    input  wire [7:0] d_i,         // D0-7 bus input (driven by the host)
    output reg  [7:0] d_o,         // D0-7 bus output (towards the host)
    output reg        d_oe,        // D0-7 output enable (read cycle)
    input  wire [1:0] rs_i,        // RS0-1 register select
    input  wire       rnotw_i,     // RnotW: 1 = read, 0 = write
    input  wire       cs_n_i,      // notCS: 0 = selected
    output wire       input_int_o,
    output wire       output_int_o,

    // Parallel link lane to the serializer (link_serial.v)
    output reg  [7:0] lnk_tx_d_o,
    output reg        lnk_tx_valid_o,
    input  wire       lnk_tx_ack_i,
    input  wire [7:0] lnk_rx_d_i,
    input  wire       lnk_rx_valid_i,
    output reg        lnk_rx_ack_o
);

    // ------------------------------------------------------------------
    // register file
    // ------------------------------------------------------------------
    reg [7:0] in_data;        // input data register (last DATA packet)
    reg       data_present;   // input status bit0
    reg       in_ie;          // input status bit1
    reg       out_ready;      // output status bit0
    reg       out_ie;         // output status bit1

    // selects latched when notCS goes low (section 6.4)
    reg [1:0] rs_lat;
    reg       rw_lat;
    reg       cs_n_d;
    wire      cs_fall = cs_n_d & ~cs_n_i;
    wire      cs_rise = ~cs_n_d & cs_n_i;

    // A delivered DATA byte is a *new* byte on the rising edge of the lane
    // valid. link_serial holds the valid level until lnk_rx_ack_o, so a
    // level trigger would re-latch the byte after a read cleared the flag.
    reg  lnk_rx_valid_d;
    wire lnk_rx_rise = lnk_rx_valid_i & ~lnk_rx_valid_d;

    // ------------------------------------------------------------------
    // D0-7 read path: high-Z unless selected and reading (section 6.1)
    // ------------------------------------------------------------------
    always @* begin
        d_o  = 8'h00;
        d_oe = 1'b0;
        if (!cs_n_i && rw_lat) begin
            case (rs_lat)
                2'b00: begin d_o = in_data;                          d_oe = 1'b1; end
                2'b10: begin d_o = {6'b0, in_ie,   data_present};    d_oe = 1'b1; end
                2'b11: begin d_o = {6'b0, out_ie,  out_ready};       d_oe = 1'b1; end
                default: ;   // 2'b01 read is Invalid -> bus stays high-Z
            endcase
        end
    end

    assign input_int_o  = data_present & in_ie;
    assign output_int_o = out_ready & out_ie;

    // ------------------------------------------------------------------
    // link receive: latch the DATA packet, do not ack until it is read
    // (section 6.4.1/6.7)
    // ------------------------------------------------------------------
    // link transmit: a data-register write starts the frame; output-ready is
    // restated when link_serial reports the acknowledge arrived.
    // ------------------------------------------------------------------
    always @(posedge clk_i) begin
        if (rst_i) begin
            in_data        <= 8'h00;
            data_present   <= 1'b0;
            in_ie          <= 1'b0;
            out_ready      <= 1'b1;   // set high by Reset (section 3.5/6.4.4)
            out_ie         <= 1'b0;
            lnk_tx_d_o     <= 8'h00;
            lnk_tx_valid_o <= 1'b0;
            lnk_rx_ack_o   <= 1'b0;
            rs_lat         <= 2'b00;
            rw_lat         <= 1'b0;
            cs_n_d         <= 1'b1;
            lnk_rx_valid_d <= 1'b0;
        end else begin
            cs_n_d         <= cs_n_i;
            lnk_rx_valid_d <= lnk_rx_valid_i;
            lnk_tx_valid_o <= 1'b0;   // one-cycle pulse to link_serial
            lnk_rx_ack_o   <= 1'b0;   // one-cycle pulse to link_serial

            // A newly received DATA byte fills the buffer.
            if (lnk_rx_rise) begin
                in_data      <= lnk_rx_d_i;
                data_present <= 1'b1;
            end

            // The byte just transmitted was acknowledged by the peer.
            if (lnk_tx_ack_i) begin
                out_ready <= 1'b1;
            end

            // Read of the input data register: clear data-present and send
            // the acknowledge frame. One shot at notCS low, because a read
            // side effect must not repeat while notCS is held low.
            if (cs_fall && rnotw_i && (rs_i == 2'b00) && data_present) begin
                data_present <= 1'b0;
                lnk_rx_ack_o <= 1'b1;
            end

            // Write on the rising edge of notCS (section 6.2).
            if (cs_rise && !rw_lat) begin
                case (rs_lat)
                    2'b01: begin   // Write data: start the output frame
                        lnk_tx_d_o     <= d_i;
                        lnk_tx_valid_o <= 1'b1;
                        out_ready      <= 1'b0;
                    end
                    2'b10: begin   // Write input status: only int-enable matters
                        in_ie <= d_i[1];
                    end
                    2'b11: begin   // Write output status: only int-enable matters
                        out_ie <= d_i[1];
                    end
                    default: ;     // 2'b00 write is Invalid
                endcase
            end

            // Latch the register select on the falling edge (section 6.4).
            if (cs_fall) begin
                rs_lat <= rs_i;
                rw_lat <= rnotw_i;
            end
        end
    end

endmodule

`default_nettype wire
