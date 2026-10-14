// c011_mode1 - IMS C011 link adaptor, Mode 1 (peripheral interface).
//
// Phase 5. The C011 converts between an Inmos bit-serial link and a parallel
// interface. Mode 1 presents two independent, fully handshaken byte-wide
// ports (c011.pdf section 5, tables 2.2/5.1/5.2). It is selected on the real
// part by SeparateIQ (section 3.4, table 3.2: VDD -> Mode 1 @10 Mbit/s,
// ClockIn -> Mode 1 @20 Mbit/s); mode is static and "must not be changed
// dynamically", so there is no runtime mode select here.
//
// This module is the *parallel front end only*. It speaks the core's
// parallel link lane (lnk_* ports, see link_engine.v) and is wrapped by
// c011_serial.v, which adds the Phase 4c `link_serial` bit-serial engine.
// Keeping the front end separate from the serializer lets both be verified
// independently: this module against tools/c011.py (cycle-accurate front-end
// golden), and the combination in the round-trip integration test.
//
// Input port handshake (c011.pdf section 5.1, figure 5.1):
//   1. peripheral drives I0-7 and raises IValid;
//   2. the adaptor transmits the byte over LinkOut (lnk_tx_*);
//   3. after the DATA frame completes AND the acknowledge frame arrives on
//      LinkIn (link_serial pulses lnk_tx_ack_i), the adaptor raises IAck;
//   4. the peripheral drops IValid; the adaptor then drops IAck.
//   New data must not be put onto I0-7 until IAck returns low.
//
// Output port handshake (c011.pdf section 5.2, figure 5.2):
//   1. a DATA packet received on LinkIn is presented on Q0-7 and QValid is
//      raised;
//   2. the peripheral reads the byte and raises QAck;
//   3. the adaptor sends an acknowledge frame out LinkOut (lnk_rx_ack_o, a
//      one-cycle pulse to link_serial) and drops QValid.
//
// Verilog-2001; LowRISC style subset; synchronous active-high rst_i.

`default_nettype none

module c011_mode1 (
    input  wire       clk_i,
    input  wire       rst_i,

    // Mode 1 peripheral port (c011.pdf table 2.2)
    input  wire [7:0] i_d_i,       // I0-7: parallel input bus
    input  wire       ivalid_i,    // IValid: I0-7 is valid
    output reg        iack_o,      // IAck: I0-7 received by the other link
    output wire [7:0] q_d_o,       // Q0-7: parallel output bus
    output reg        qvalid_o,    // QValid: Q0-7 is valid
    input  wire       qack_i,      // QAck: device read Q0-7

    // Parallel link lane to the serializer (link_serial.v)
    output reg  [7:0] lnk_tx_d_o,
    output reg        lnk_tx_valid_o,
    input  wire       lnk_tx_ack_i,
    input  wire [7:0] lnk_rx_d_i,
    input  wire       lnk_rx_valid_i,
    output reg        lnk_rx_ack_o
);

    // ------------------------------------------------------------------
    // Input port: I0-7/IValid -> link (section 5.1)
    // ------------------------------------------------------------------
    localparam [1:0] II_IDLE = 2'd0,   // waiting for IValid
                     II_SEND = 2'd1,   // DATA frame out, waiting for the ack
                     II_ACK  = 2'd2;   // IAck held high until IValid drops

    reg [1:0] ii_state;

    always @(posedge clk_i) begin
        if (rst_i) begin
            ii_state       <= II_IDLE;
            iack_o         <= 1'b0;
            lnk_tx_d_o     <= 8'h00;
            lnk_tx_valid_o <= 1'b0;
        end else begin
            // Submit one byte per host transaction. The serializer latches
            // this pulse and owns it until ACK; the adapter then waits for
            // the host to release IValid before accepting another byte.
            lnk_tx_valid_o <= 1'b0;
            case (ii_state)
                II_IDLE: begin
                    if (ivalid_i) begin
                        lnk_tx_d_o     <= i_d_i;
                        lnk_tx_valid_o <= 1'b1;
                        ii_state       <= II_SEND;
                    end
                end
                II_SEND: begin
                    // link_serial pulses lnk_tx_ack_i once the DATA frame has
                    // been sent and its acknowledge frame received; only then
                    // may IAck go high (section 5.1 / table 5.1 note 3).
                    if (lnk_tx_ack_i) begin
                        iack_o   <= 1'b1;
                        ii_state <= II_ACK;
                    end
                end
                II_ACK: begin
                    // Handshake completes when the peripheral drops IValid.
                    if (!ivalid_i) begin
                        iack_o   <= 1'b0;
                        ii_state <= II_IDLE;
                    end
                end
                default: ii_state <= II_IDLE;
            endcase
        end
    end

    // ------------------------------------------------------------------
    // Output port: link -> Q0-7/QValid (section 5.2)
    // ------------------------------------------------------------------
    localparam [1:0] QO_IDLE = 2'd0,   // waiting for a DATA packet
                     QO_WAIT = 2'd1,   // QValid held, waiting for QAck
                     QO_DONE = 2'd2;   // ack sent, waiting for QAck low

    reg [1:0] qo_state;
    reg [7:0] q_data;
    reg       lnk_rx_valid_d;
    // A delivered DATA byte is a *new* byte on the rising edge of the lane
    // valid. link_serial holds the valid level until link_rx_ack_o, so a
    // level trigger would present the same byte again after the handshake.
    wire lnk_rx_rise = lnk_rx_valid_i & ~lnk_rx_valid_d;

    assign q_d_o = q_data;

    always @(posedge clk_i) begin
        if (rst_i) begin
            qo_state      <= QO_IDLE;
            q_data        <= 8'h00;
            qvalid_o      <= 1'b0;
            lnk_rx_ack_o  <= 1'b0;
            lnk_rx_valid_d <= 1'b0;
        end else begin
            lnk_rx_valid_d <= lnk_rx_valid_i;
            lnk_rx_ack_o <= 1'b0;   // one-cycle pulse to link_serial
            case (qo_state)
                QO_IDLE: begin
                    if (lnk_rx_rise) begin
                        q_data   <= lnk_rx_d_i;
                        qvalid_o <= 1'b1;
                        qo_state <= QO_WAIT;
                    end
                end
                QO_WAIT: begin
                    // The peripheral has read the byte: ack the link (which
                    // emits the acknowledge frame) and drop QValid.
                    if (qack_i) begin
                        lnk_rx_ack_o <= 1'b1;
                        qvalid_o     <= 1'b0;
                        qo_state     <= QO_DONE;
                    end
                end
                QO_DONE: begin
                    // QAck may be changed once QValid is low; wait for the
                    // peripheral to release it before accepting new data.
                    // A new DATA byte can nonetheless arrive while QAck is
                    // still high (the output buffer is overwritten; c011.pdf
                    // section 5.2, table 5.2 note 4, and figure 5.2 shows
                    // back-to-back packets). Latch it and re-present, so a
                    // delivered byte is never dropped unacknowledged.
                    if (lnk_rx_rise) begin
                        q_data   <= lnk_rx_d_i;
                        qvalid_o <= 1'b1;
                        qo_state <= QO_WAIT;
                    end else if (!qack_i) begin
                        qo_state <= QO_IDLE;
                    end
                end
                default: qo_state <= QO_IDLE;
            endcase
        end
    end

endmodule

`default_nettype wire
