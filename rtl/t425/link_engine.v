// link_engine - T425 hard-channel / link transport engine (Phase 4b).
//
// One instance per core (mirrors the microcode's single engine process,
// t414b.occ LinkOut/LinkIn 264-401). It owns the eight hard channels:
//   hc 0..3 = LinkN Out (TX), hc 4..7 = LinkN In (RX), ports at
//   PORT_BASE + 4*hc (0x80000000..0x8000001C).
//
// It is a SECOND RAM master: the out channels read transfer data from RAM
// and the in channels write it back, using e_* ports that never touch the
// CPU write trace channel (transport-internal, like timer firings).
//
// CPU interface (t414b.occ 986-990 HardChannelInputOutputAction and 632-665
// HandleChannelRequest):
//   - cmd_* is a one-cycle CPU->engine token. cmd_done_o pulses the cycle
//     after cmd_valid_i with cmd_reply_o valid (StatusEnquiry / ResetRequest
//     are synchronous; PerformIO/Enable and the ACKs are fire-and-forget).
//   - The transport itself only advances while step_i is pulsed (the CPU
//     pumps it to quiescence at each scheduler boundary), so the RTL matches
//     the golden model's engine.pump() deterministically. active_o is high
//     whenever any channel can make progress this cycle.
//   - Completion raises a per-channel pending event, exposed via pend0/pend1
//     (lowest hard-channel index per priority, matching pending_hc scan
//     order) and cleared by an ACK token.
//
// Wire side: four independent parallel byte lanes, flat ports, no headers.
// Each direction is valid + data[7:0] with a per-byte ack; the consumer
// knows the count from its pending op. Loopback (single core) or cross-core
// wiring is done outside this module.

`default_nettype none

module link_engine (
    input  wire        clk_i,
    input  wire        rst_i,   // synchronous, active-high

    // CPU -> engine token channel
    input  wire        cmd_valid_i,
    input  wire [2:0]  cmd_hc_i,
    input  wire [2:0]  cmd_op_i,     // 1=PerformIO 2=Enable 3=StatusEnquiry
                                     // 4=ResetRequest 5=AckRun 6=AckReady
    input  wire [31:0] cmd_pri_i,
    input  wire [31:0] cmd_ptr_i,
    input  wire [31:0] cmd_cnt_i,
    output reg         cmd_done_o,
    output reg  [2:0]  cmd_reply_o,  // 2=ReadyRequest 3=ReadyFALSE 4=AckReset

    // transport pump
    input  wire        step_i,       // pulse: advance one transport pass
    output wire        active_o,     // combinational: some channel can progress
    output wire        busy_o,       // requested or pending event outstanding

    // pending engine -> CPU events, per priority
    output wire        pend0_valid_o,
    output wire [2:0]  pend0_hc_o,
    output wire [2:0]  pend0_tok_o,  // 1=RunRequest 2=ReadyRequest
    output wire        pend1_valid_o,
    output wire [2:0]  pend1_hc_o,
    output wire [2:0]  pend1_tok_o,

    // second RAM master port
    output wire [31:0] e_raddr_o,
    input  wire [31:0] e_rdata_i,
    output reg         e_we_o,
    output reg  [31:0] e_waddr_o,
    output reg  [3:0]  e_wbe_o,
    output reg  [31:0] e_wdata_o,

    // parallel link lanes (flat, one group per physical link)
    output wire [7:0]  link0_out_d_o,
    output wire        link0_out_valid_o,
    input  wire        link0_out_ack_i,
    input  wire [7:0]  link0_in_d_i,
    input  wire        link0_in_valid_i,
    output wire        link0_in_ack_o,
    output wire [7:0]  link1_out_d_o,
    output wire        link1_out_valid_o,
    input  wire        link1_out_ack_i,
    input  wire [7:0]  link1_in_d_i,
    input  wire        link1_in_valid_i,
    output wire        link1_in_ack_o,
    output wire [7:0]  link2_out_d_o,
    output wire        link2_out_valid_o,
    input  wire        link2_out_ack_i,
    input  wire [7:0]  link2_in_d_i,
    input  wire        link2_in_valid_i,
    output wire        link2_in_ack_o,
    output wire [7:0]  link3_out_d_o,
    output wire        link3_out_valid_o,
    input  wire        link3_out_ack_i,
    input  wire [7:0]  link3_in_d_i,
    input  wire        link3_in_valid_i,
    output wire        link3_in_ack_o
);

    // token encoding (mirrors golden.py)
    localparam [2:0] OP_PERFORM      = 3'd1,
                     OP_ENABLE       = 3'd2,
                     OP_STATUS       = 3'd3,
                     OP_RESET        = 3'd4,
                     OP_ACK_RUN      = 3'd5,
                     OP_ACK_READY    = 3'd6;
    localparam [2:0] EVT_NONE       = 3'd0,
                     EVT_RUN        = 3'd1,
                     EVT_READY      = 3'd2;
    localparam [2:0] REPLY_READY    = 3'd2,
                     REPLY_FALSE    = 3'd3,
                     REPLY_ACKRESET = 3'd4;

    // per hard-channel state. kind = out for hc<4, in for hc>=4.
    reg [31:0] ch_pri  [0:7];
    reg [31:0] ch_ptr  [0:7];   // PointerReg: transfer cursor (byte addr)
    reg [31:0] ch_cnt  [0:7];   // CountReg: bytes remaining
    reg [2:0]  ch_evt  [0:7];   // pending engine->CPU event (0=none)
    reg        ch_req  [0:7];   // requested (PerformIO armed)
    reg        ch_rdy  [0:7];   // out: can initiate a send; in: wire byte latched
    reg        ch_en   [0:7];   // in: armed ALT guard
    reg [7:0]  ch_byte [0:7];   // out: byte committed to the wire; in: latched byte
    reg        ch_ov   [0:7];   // out: a committed byte is on the wire (awaiting ack)

    integer    i, k;

    // ------------------------------------------------------------------
    // wire aliases into arrays (flat ports)
    wire [7:0]  in_d    [0:3];
    wire        in_valid[0:3];
    wire        out_ack [0:3];
    assign in_d[0]     = link0_in_d_i;     assign in_d[1]     = link1_in_d_i;
    assign in_d[2]     = link2_in_d_i;     assign in_d[3]     = link3_in_d_i;
    assign in_valid[0] = link0_in_valid_i; assign in_valid[1] = link1_in_valid_i;
    assign in_valid[2] = link2_in_valid_i; assign in_valid[3] = link3_in_valid_i;
    assign out_ack[0]  = link0_out_ack_i;  assign out_ack[1]  = link1_out_ack_i;
    assign out_ack[2]  = link2_out_ack_i;  assign out_ack[3]  = link3_out_ack_i;

    // ------------------------------------------------------------------
    // combinational per-pass selectors: act on at most one out send (RAM
    // read) and one in consume (RAM write) per cycle; the remaining
    // channels stay active and are serviced on later passes, so pump()
    // still runs to quiescence. Golden processes channels 0..7 in order;
    // lowest-index selection here reproduces that ordering.
    reg        send_valid;
    reg [2:0]  send_n;
    reg        cons_valid;
    reg [2:0]  cons_n;
    always @* begin
        send_valid = 1'b0; send_n = 3'd0;
        for (k = 3; k >= 0; k = k - 1)
            if (ch_req[k] && ch_rdy[k] && (ch_cnt[k] != 32'd0)) begin
                send_valid = 1'b1;
                send_n     = k[2:0];
            end
        cons_valid = 1'b0; cons_n = 3'd4;
        for (k = 7; k >= 4; k = k - 1)
            if (ch_req[k] && ch_rdy[k]) begin
                cons_valid = 1'b1;
                cons_n     = k[2:0];
            end
    end

    // active: any channel able to make progress this cycle
    reg act;
    always @* begin
        act = 1'b0;
        for (k = 0; k < 4; k = k + 1)
            if (ch_req[k] && ch_rdy[k]) act = 1'b1;
        for (k = 4; k < 8; k = k + 1) begin
            if (ch_req[k]  && ch_rdy[k])  act = 1'b1;
            if (ch_en[k]   && ch_rdy[k])  act = 1'b1;
            if (in_valid[k-4] && !ch_rdy[k]) act = 1'b1;
        end
    end
    assign active_o = act;

    assign busy_o = ch_req[0] | ch_req[1] | ch_req[2] | ch_req[3] |
                    ch_req[4] | ch_req[5] | ch_req[6] | ch_req[7] |
                    (ch_evt[0] != EVT_NONE) | (ch_evt[1] != EVT_NONE) |
                    (ch_evt[2] != EVT_NONE) | (ch_evt[3] != EVT_NONE) |
                    (ch_evt[4] != EVT_NONE) | (ch_evt[5] != EVT_NONE) |
                    (ch_evt[6] != EVT_NONE) | (ch_evt[7] != EVT_NONE);

    // pending events, lowest hard-channel index per priority
    reg        p0v, p1v;
    reg [2:0]  p0hc, p1hc, p0tok, p1tok;
    always @* begin
        p0v = 1'b0; p0hc = 3'd0; p0tok = EVT_NONE;
        p1v = 1'b0; p1hc = 3'd0; p1tok = EVT_NONE;
        for (k = 7; k >= 0; k = k - 1)
            if (ch_evt[k] != EVT_NONE) begin
                if (ch_pri[k][0] == 1'b0) begin
                    p0v = 1'b1; p0hc = k[2:0]; p0tok = ch_evt[k];
                end else begin
                    p1v = 1'b1; p1hc = k[2:0]; p1tok = ch_evt[k];
                end
            end
    end
    assign pend0_valid_o = p0v;
    assign pend0_hc_o    = p0hc;
    assign pend0_tok_o   = p0tok;
    assign pend1_valid_o = p1v;
    assign pend1_hc_o    = p1hc;
    assign pend1_tok_o   = p1tok;

    // ------------------------------------------------------------------
    // out lane drivers: a byte is only exposed once the engine has
    // committed it (ch_ov set at the send step, ch_byte captured from RAM
    // then). This is what makes the lane safe across two independent engine
    // clocks: a peer ack between the sender's steps cannot re-present the
    // previous byte, because ch_byte/ch_ptr both advanced at send time
    // (mirrors golden HardChan.pump_one's send+ptr++ atomicity).
    assign e_raddr_o = send_valid ? ch_ptr[send_n] : 32'h0;

    assign link0_out_valid_o = ch_ov[0];
    assign link1_out_valid_o = ch_ov[1];
    assign link2_out_valid_o = ch_ov[2];
    assign link3_out_valid_o = ch_ov[3];

    assign link0_out_d_o = ch_byte[0];
    assign link1_out_d_o = ch_byte[1];
    assign link2_out_d_o = ch_byte[2];
    assign link3_out_d_o = ch_byte[3];

    // in acks: asserted in the cycle the byte is consumed from the lane
    assign link0_in_ack_o = step_i && cons_valid && (cons_n == 3'd4);
    assign link1_in_ack_o = step_i && cons_valid && (cons_n == 3'd5);
    assign link2_in_ack_o = step_i && cons_valid && (cons_n == 3'd6);
    assign link3_in_ack_o = step_i && cons_valid && (cons_n == 3'd7);

    // ------------------------------------------------------------------
    always @(posedge clk_i) begin
        if (rst_i) begin
            for (i = 0; i < 8; i = i + 1) begin
                ch_pri[i]  <= 32'h0;
                ch_ptr[i]  <= 32'h0;
                ch_cnt[i]  <= 32'h0;
                ch_evt[i]  <= EVT_NONE;
                ch_req[i]  <= 1'b0;
                ch_en[i]   <= 1'b0;
                ch_byte[i] <= 8'h0;
                ch_ov[i]   <= 1'b0;
                if (i < 4) ch_rdy[i] <= 1'b1;   // out: ready to send
                else       ch_rdy[i] <= 1'b0;   // in: no byte latched
            end
            cmd_done_o  <= 1'b0;
            cmd_reply_o <= 3'd0;
            e_we_o      <= 1'b0;
            e_waddr_o   <= 32'h0;
            e_wbe_o     <= 4'hF;
            e_wdata_o   <= 32'h0;
        end else begin
            cmd_done_o <= 1'b0;
            e_we_o     <= 1'b0;

            // ---- CPU -> engine token ---------------------------------
            if (cmd_valid_i) begin
                cmd_done_o <= 1'b1;
                case (cmd_op_i)
                    OP_PERFORM: begin
                        ch_pri[cmd_hc_i] <= cmd_pri_i;
                        ch_ptr[cmd_hc_i] <= cmd_ptr_i;
                        ch_cnt[cmd_hc_i] <= cmd_cnt_i;
                        ch_req[cmd_hc_i] <= 1'b1;
                    end
                    OP_ENABLE: begin
                        ch_pri[cmd_hc_i] <= cmd_pri_i;
                        ch_en[cmd_hc_i]  <= 1'b1;
                    end
                    OP_STATUS: begin
                        // enquiry supersedes any pending wake and disarms
                        // Enable; an out link has no enquiry handler and
                        // answers ReadyFALSE (FINDINGS.md)
                        ch_pri[cmd_hc_i] <= cmd_pri_i;
                        ch_evt[cmd_hc_i] <= EVT_NONE;
                        ch_en[cmd_hc_i]  <= 1'b0;
                        cmd_reply_o <= (cmd_hc_i[2] && ch_rdy[cmd_hc_i]) ?
                                       REPLY_READY : REPLY_FALSE;
                    end
                    OP_RESET: begin
                        ch_pri[cmd_hc_i] <= cmd_pri_i;
                        ch_evt[cmd_hc_i] <= EVT_NONE;
                        ch_req[cmd_hc_i] <= 1'b0;
                        ch_en[cmd_hc_i]  <= 1'b0;
                        if (cmd_hc_i[2]) begin
                            ch_rdy[cmd_hc_i]  <= 1'b0;
                            ch_byte[cmd_hc_i] <= 8'h0;
                        end else begin
                            ch_rdy[cmd_hc_i] <= 1'b1;
                            ch_ov[cmd_hc_i]  <= 1'b0;
                        end
                        cmd_reply_o <= REPLY_ACKRESET;
                    end
                    OP_ACK_RUN, OP_ACK_READY: begin
                        ch_evt[cmd_hc_i] <= EVT_NONE;
                    end
                    default: ;
                endcase
            end

            // ---- per-byte ack retirement (not gated by our pump) -----
            // The peer's in_ack is a one-cycle pulse from its own engine
            // step, which need not align with ours, so sample it every
            // clock: retire the committed wire byte and re-arm the sender.
            for (k = 0; k < 4; k = k + 1)
                if (ch_ov[k] && out_ack[k]) begin
                    ch_ov[k]  <= 1'b0;
                    ch_rdy[k] <= 1'b1;
                end

            // ---- transport pass --------------------------------------
            if (step_i) begin
                // out: finish when the last byte has been acked (ch_rdy
                // re-armed with cnt==0) - golden's RunRequest point
                for (k = 0; k < 4; k = k + 1) begin
                    if (ch_req[k] && ch_rdy[k] && (ch_cnt[k] == 32'd0)) begin
                        ch_req[k] <= 1'b0;
                        ch_evt[k] <= EVT_RUN;
                    end
                end
                if (send_valid) begin
                    // capture the byte and advance the cursor together, so
                    // a later ack can never re-present it (golden pump_one
                    // does rx_byte + ptr++ atomically)
                    ch_byte[send_n] <= e_rdata_i[8*ch_ptr[send_n][1:0] +: 8];
                    ch_ptr[send_n]  <= ch_ptr[send_n] + 32'd1;
                    ch_cnt[send_n]  <= ch_cnt[send_n] - 32'd1;
                    ch_rdy[send_n]  <= 1'b0;      // wait for the per-byte ack
                    ch_ov[send_n]   <= 1'b1;      // byte committed to the wire
                end

                // in: latch a wire byte into the (empty) buffer
                for (k = 4; k < 8; k = k + 1)
                    if (!ch_rdy[k] && in_valid[k-4]) begin
                        ch_byte[k] <= in_d[k-4];
                        ch_rdy[k]  <= 1'b1;
                    end

                // in: a pending transfer consumes bytes before an armed
                // guard can notify (t414b.occ 356-382)
                for (k = 4; k < 8; k = k + 1) begin
                    if (ch_rdy[k]) begin
                        if (ch_req[k]) begin
                            if (cons_valid && (cons_n == k[2:0])) begin
                                ch_ptr[k] <= ch_ptr[k] + 32'd1;
                                ch_cnt[k] <= ch_cnt[k] - 32'd1;
                                ch_rdy[k] <= 1'b0;
                                if (ch_cnt[k] == 32'd1) begin
                                    ch_req[k] <= 1'b0;
                                    ch_evt[k] <= EVT_RUN;
                                end
                            end
                        end else if (ch_en[k]) begin
                            ch_en[k]  <= 1'b0;
                            ch_evt[k] <= EVT_READY;
                        end
                    end
                end

                // engine RAM write for the selected consumer
                if (cons_valid) begin
                    e_we_o    <= 1'b1;
                    e_waddr_o <= ch_ptr[cons_n];
                    e_wbe_o   <= 4'h1 << ch_ptr[cons_n][1:0];
                    e_wdata_o <= {24'h0, ch_byte[cons_n]} << (8*ch_ptr[cons_n][1:0]);
                end
            end
        end
    end

endmodule

`default_nettype wire