// link_serial - Inmos T425 bit-serial link serializer (Phase 4c).
//
// Wraps the core's parallel link lane (see link_engine.v) around the Inmos
// bit-serial wire. One instance per physical link; the C011/C012 clone
// (Phase 5) wraps this again with a register/host-bus front end.
//
// ---------------------------------------------------------------------------
// Wire protocol (t425.pdf section 7)
// ---------------------------------------------------------------------------
// "The quiescent state of a link output is low. Each data byte is transmitted
// as a high start bit followed by a one bit followed by eight data bits
// followed by a low stop bit. The least significant bit of data is transmitted
// first. After transmitting a data byte the sender waits for the acknowledge,
// which consists of a high start bit followed by a zero bit."
//
//   idle line          : 0
//   DATA frame (11 bit): start=1, marker=1, d0..d7 (LSB first), stop=0
//   ACK  frame ( 3 bit): start=1, marker=0, stop=0
//
// The marker bit (first bit after start) selects the frame type: marker=1 =>
// an 11-bit DATA frame, marker=0 => a 3-bit ACK frame. The eight data bits are
// sent unmodified, LSB first.
//
// Full duplex: ser_out carries our DATA frames and our ACKs of the peer's
// DATA; ser_in carries the peer's DATA and the peer's ACKs of our DATA.
//
// ---------------------------------------------------------------------------
// Timing contract (parameterised bit rate + oversampling)
// ---------------------------------------------------------------------------
// CLKS_PER_BIT  : reference-clock cycles per bit period (sets bit rate).
//                 e.g. 40 MHz reference, 10 Mbit/s -> 4.
// OVERSAMPLE    : receiver samples per bit; must divide CLKS_PER_BIT.
//                 The receiver samples the *centre* of each bit (or a
//                 3-sample majority when OVERSAMPLE >= 3), starts its bit
//                 clock on the detected start edge and resyncs to the
//                 idle-LOW line per token. Requires 4 <= CLKS_PER_BIT <= 5041
//                 so the timeout of 13 bit periods fits the 16-bit counters.
//
// TX divides the reference clock by CLKS_PER_BIT (no PLL). The receiver
// front end synchronises the input before rising-edge detection. Its bit
// counter starts on the following edge: BASE0+1 is the first sample's offset
// from the synchronised start edge. Centre the majority window at HALF so
// its final stop-bit sample precedes the next token's start, including at
// OVERSAMPLE=3. The single-sample path retains its original offset.
//
// Backpressure: a new TX DATA byte is not started until the previous byte's
// ACK frame has arrived on ser_in; a received DATA byte is held on
// par_rx_valid_o until the engine asserts par_rx_ack_i, after which the ACK
// frame is emitted. The parser remains active to receive inbound TX ACKs.

`default_nettype none

module link_serial #(
    parameter integer CLKS_PER_BIT = 4,
    parameter integer OVERSAMPLE   = 4
)(
    input  wire        clk_i,
    input  wire        rst_i,   // synchronous, active-high

    // parallel TX side (engine -> wire): valid is held until par_tx_ack_o
    input  wire [7:0]  par_tx_d_i,
    input  wire        par_tx_valid_i,
    output reg         par_tx_ack_o,

    // parallel RX side (wire -> engine): valid held until par_rx_ack_i
    output reg  [7:0]  par_rx_d_o,
    output reg         par_rx_valid_o,
    input  wire        par_rx_ack_i,

    // serial wire
    output wire        ser_out_o,
    input  wire        ser_in_i
);

    // Reject unsupported geometry before narrowing parameters below. These
    // elaboration guards add no hardware for any valid configuration.
    generate
        if (CLKS_PER_BIT < 4 || CLKS_PER_BIT > 5041 ||
            OVERSAMPLE < 1 || OVERSAMPLE > CLKS_PER_BIT ||
            (CLKS_PER_BIT % OVERSAMPLE) != 0) begin : g_invalid_timing
            invalid_link_serial_timing invalid_configuration();
        end
    endgenerate

    // ------------------------------------------------------------------
    // derived constants (16-bit so Verilog-2001 constant arithmetic can be
    // compared directly against the counters)
    // ------------------------------------------------------------------
    localparam [15:0]  S_SYNC = 16'd2;                              // sync stages
    /* verilator lint_off WIDTHTRUNC */
    localparam [15:0]  CPB    = CLKS_PER_BIT;
    localparam [15:0]  OVS    = OVERSAMPLE;
    /* verilator lint_on WIDTHTRUNC */
    localparam [15:0]  HALF   = CPB / 2;
    localparam [15:0]  STEP   = CPB / OVS;                          // sample spacing
    localparam integer NSUM   = (OVERSAMPLE >= 3) ? 3 : 1;          // samples/bit
    // Majority offsets are HALF-STEP, HALF, HALF+STEP. For all supported
    // ratios (CPB>=4, OVS>=3 dividing CPB), these lie strictly inside the bit.
    // RX_IDLE must be reached before the following rising start edge.
    localparam [15:0]  BASE0  = (NSUM == 3) ? HALF - STEP - 16'd1 :
                                           HALF - S_SYNC;
    /* verilator lint_off WIDTHTRUNC */
    localparam [15:0]  NSTEP  = (NSUM - 1) * STEP;                  // extra span
    /* verilator lint_on WIDTHTRUNC */
    localparam [15:0]  TOUT   = 13 * CPB;                           // frame timeout
    localparam [1:0]   NSM1   = (NSUM == 3) ? 2'd2 : 2'd0;          // last sample idx

    // output engine
    localparam [1:0] OC_IDLE = 2'd0, OC_DATA = 2'd1, OC_ACK = 2'd2;
    // tx fsm
    localparam [1:0] TX_IDLE = 2'd0, TX_SEND = 2'd1, TX_WAIT = 2'd2;
    // rx fsm
    localparam [1:0] RX_IDLE = 2'd0, RX_RECV = 2'd1,
                     RX_RESYNC = 2'd3;
    // received frame type
    localparam [1:0] RT_NONE = 2'd0, RT_DATA = 2'd1, RT_ACK = 2'd2;

    reg [1:0]  oc_state;
    reg [3:0]  oc_bit;
    reg [15:0] oc_cnt;
    reg [10:0] oc_dshift;          // {stop=0, d7..d0, marker=1, start=1}
    reg [2:0]  oc_ashift;          // {stop=0, marker=0, start=1}

    reg [1:0]  tx_state;
    reg [7:0]  tx_data;

    reg [1:0]  rx_state;
    reg [1:0]  rx_type;
    reg [3:0]  rx_bitidx;
    reg [10:0] rx_frame;
    reg [15:0] rx_t;
    reg [15:0] rx_next;
    reg [2:0]  rx_sacc;
    reg [1:0]  rx_scnt;
    reg [15:0] rs_cnt;             // resync: consecutive idle-low cycles

    reg        ack_pending;        // owe the peer an ACK frame
    reg        rx_ack_eligible;   // token began during an active TX frame/wait
    reg        ack_flag;           // ACK frame received (completes our TX)

    reg [2:0]  sync_r;             // ser_in synchroniser
    reg        ser_s_d;            // delayed, for rising-edge detect
    wire       ser_s = sync_r[2];
    wire       rise_edge  = ~ser_s_d & ser_s;

    // majority of the (up to) three samples captured for the current bit
    wire [2:0] sacc_n = {rx_sacc[1:0], ser_s};
    wire       samp_bit = (NSUM == 3)
        ? ((sacc_n[0] & sacc_n[1]) | (sacc_n[1] & sacc_n[2]) | (sacc_n[0] & sacc_n[2]))
        : sacc_n[0];

    // idle = LOW; each frame is shifted out start-bit first (bit 0)
    assign ser_out_o = (oc_state == OC_IDLE) ? 1'b0 :
                       (oc_state == OC_DATA) ? oc_dshift[oc_bit] :
                                               oc_ashift[oc_bit[1:0]];

    always @(posedge clk_i) begin
        if (rst_i) begin
            oc_state    <= OC_IDLE;
            oc_bit      <= 4'd0;
            oc_cnt      <= 16'd0;
            oc_dshift   <= 11'h0;
            oc_ashift   <= 3'h0;
            tx_state    <= TX_IDLE;
            tx_data     <= 8'h0;
            rx_state    <= RX_IDLE;
            rx_type     <= RT_NONE;
            rx_bitidx   <= 4'd0;
            rx_frame    <= 11'h0;
            rx_t        <= 16'd0;
            rx_next     <= 16'd0;
            rx_sacc     <= 3'h0;
            rx_scnt     <= 2'd0;
            rs_cnt      <= 16'd0;
            ack_pending <= 1'b0;
            rx_ack_eligible <= 1'b0;
            ack_flag    <= 1'b0;
            par_tx_ack_o   <= 1'b0;
            par_rx_d_o     <= 8'h0;
            par_rx_valid_o <= 1'b0;
            sync_r      <= 3'h0;   // line idles low
            ser_s_d     <= 1'b0;
        end else begin
            // ---- input synchroniser + rising-edge detect --------------------
            sync_r[0] <= ser_in_i;
            sync_r[1] <= sync_r[0];
            sync_r[2] <= sync_r[1];
            ser_s_d   <= ser_s;

            par_tx_ack_o <= 1'b0;      // one-cycle default

            // Byte ownership is independent of the wire parser: withholding
            // consumption must never prevent the opposite TX from completing.
            if (par_rx_valid_o && par_rx_ack_i) begin
                par_rx_valid_o <= 1'b0;
                ack_pending <= 1'b1;
            end

            // ---- output engine (TX data frames / RX ack frames) ------
            case (oc_state)
                OC_IDLE: begin
                    if (ack_pending) begin
                        // ACK: start=1, marker=0, stop=0
                        oc_ashift <= 3'b001;
                        oc_bit    <= 4'd0;
                        oc_cnt    <= 16'd0;
                        oc_state  <= OC_ACK;
                    end else if (tx_state == TX_SEND) begin
                        // DATA: start=1, marker=1, d0..d7, stop=0
                        oc_dshift <= {1'b0, tx_data, 1'b1, 1'b1};
                        oc_bit    <= 4'd0;
                        oc_cnt    <= 16'd0;
                        oc_state  <= OC_DATA;
                    end
                end
                OC_DATA: begin
                    if (oc_cnt == (CPB - 16'd1)) begin
                        oc_cnt <= 16'd0;
                        if (oc_bit == 4'd10) begin
                            oc_state <= OC_IDLE;
                            tx_state <= TX_WAIT;   // last bit shifted out
                        end else begin
                            oc_bit <= oc_bit + 4'd1;
                        end
                    end else begin
                        oc_cnt <= oc_cnt + 16'd1;
                    end
                end
                OC_ACK: begin
                    if (oc_cnt == (CPB - 16'd1)) begin
                        oc_cnt <= 16'd0;
                        if (oc_bit == 4'd2) begin
                            oc_state    <= OC_IDLE;
                            ack_pending <= 1'b0;   // ACK fully sent
                        end else begin
                            oc_bit <= oc_bit + 4'd1;
                        end
                    end else begin
                        oc_cnt <= oc_cnt + 16'd1;
                    end
                end
                default: oc_state <= OC_IDLE;
            endcase

            // ---- TX handshake fsm ------------------------------------
            case (tx_state)
                TX_IDLE: begin
                    // ACK retirement is sampled by a registered producer on this
                    // edge; its old valid/data must not be captured again.
                    if (par_tx_valid_i && !par_tx_ack_o) begin
                        tx_data  <= par_tx_d_i;
                        tx_state <= TX_SEND;
                    end
                end
                TX_SEND: ;     // output engine advances us to TX_WAIT
                TX_WAIT: begin
                    if (ack_flag) begin
                        par_tx_ack_o <= 1'b1;   // byte acknowledged
                        ack_flag     <= 1'b0;
                        tx_state     <= TX_IDLE;
                    end
                end
                default: tx_state <= TX_IDLE;
            endcase

            // ---- receiver fsm ----------------------------------------
            case (rx_state)
                RX_IDLE: begin
                    rx_t    <= 16'd0;
                    rx_next <= BASE0;
                    rx_scnt <= 2'd0;
                    // Always listen: we must still capture the peer's ACK
                    // frames even while we owe an ACK of our own.
                    if (rise_edge) begin
                        // Preserve overlapping ACKs, but never bank idle tokens
                        // as credit for a byte queued or captured later.
                        rx_ack_eligible <= !ack_flag &&
                                           ((oc_state == OC_DATA) ||
                                            (tx_state == TX_WAIT));
                        rx_state  <= RX_RECV;
                        rx_bitidx <= 4'd0;
                        rx_type   <= RT_NONE;
                        rx_frame  <= 11'h0;
                        rx_sacc   <= 3'h0;
                    end
                end

                RX_RECV: begin
                    rx_t <= rx_t + 16'd1;
                    if (rx_t > TOUT) begin
                        rx_state <= RX_RESYNC;         // resync on timeout
                    end else if (rx_t == rx_next) begin
                        rx_sacc <= sacc_n;
                        if (rx_scnt == NSM1) begin
                            // all samples for this bit captured: decode it
                            rx_scnt <= 2'd0;
                            rx_next <= rx_next + CPB - NSTEP;
                            if (rx_bitidx == 4'd0) begin
                                if (samp_bit != 1'b1)
                                    rx_state <= RX_RESYNC; // start not high
                                else
                                    rx_bitidx <= 4'd1;
                            end else if (rx_bitidx == 4'd1) begin
                                rx_frame[1] <= samp_bit;
                                rx_type     <= samp_bit ? RT_DATA : RT_ACK;
                                rx_bitidx   <= 4'd2;
                            end else begin
                                rx_frame[rx_bitidx] <= samp_bit;
                                if (rx_bitidx ==
                                        ((rx_type == RT_DATA) ? 4'd10 : 4'd2)) begin
                                    if (samp_bit != 1'b0) begin
                                        rx_state <= RX_RESYNC; // bad stop bit
                                    end else if (rx_type == RT_DATA) begin
                                        if (ack_pending || par_rx_valid_o) begin
                                            // overrun: byte already pending or
                                            // our ACK hasn't gone out yet
                                            rx_state <= RX_RESYNC;
                                        end else begin
                                            par_rx_d_o     <= rx_frame[9:2];
                                            par_rx_valid_o <= 1'b1;
                                            rx_state       <= RX_IDLE;
                                        end
                                    end else begin
                                        if (rx_ack_eligible && !ack_flag &&
                                            ((oc_state == OC_DATA) ||
                                             (tx_state == TX_WAIT)))
                                            ack_flag <= 1'b1;
                                        rx_state <= RX_IDLE;
                                    end
                                end else begin
                                    rx_bitidx <= rx_bitidx + 4'd1;
                                end
                            end
                        end else begin
                            rx_scnt <= rx_scnt + 2'd1;
                            rx_next <= rx_next + STEP;
                        end
                    end
                end

                // After a framing / overrun error, require a clean idle-low period
                // before hunting for the next start bit. This stops a
                // mid-frame edge in the corrupt remainder being re-locked as
                // a fresh start (and delivering a spurious byte).
                RX_RESYNC: begin
                    if (ser_s) begin
                        rs_cnt <= 16'd0;
                    end else if (rs_cnt == (CPB - 16'd1)) begin
                        rs_cnt   <= 16'd0;
                        rx_state <= RX_IDLE;
                    end else begin
                        rs_cnt <= rs_cnt + 16'd1;
                    end
                end

                default: rx_state <= RX_IDLE;
            endcase
        end
    end

endmodule

`default_nettype wire
