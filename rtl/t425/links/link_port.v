// link_port - one physical T425 link's transport port (Phase 4d refactor).
//
// This is a behaviour-preserving extraction from the formerly monolithic
// link_engine: each physical link owns exactly two of the eight hard
// channels (t414b.occ LinkOut/LinkIn, 264-401):
//
//   hc = LINK_IDX       (0..3) = LinkN Out (TX): reads transfer data from
//                                RAM and drives the link's out lane.
//   hc = 4 + LINK_IDX   (4..7) = LinkN In  (RX): receives lane bytes and
//                                writes them back to RAM.
//
// The hard-channel number, its channel-word address (PORT_BASE + 4*hc) and
// its ALT scan position are all derived from LINK_IDX (exposed as hc_out_o /
// hc_in_o), so there is no link-specific constant in this module and
// link_engine instantiates it four times.
//
// link_engine keeps the cross-link coordination: it routes the CPU token to
// the addressed link, arbitrates the single engine RAM port (at most one out
// send read and one in consume write per transport pass, lowest link index
// wins) and scans the eight channels' pending events in channel order. The
// per-link lane handshakes and the per-channel Count/Pointer/Data state live
// here.
//
// Conventions preserved verbatim from the monolithic link_engine:
//   * one CPU token can wait behind a selected memory operation. cmd_done_o
//     reports its completion; cmd_reply_o carries StatusEnquiry/Reset replies.
//     PerformIO/Enable have no reply token, but still signal completion.
//   * step_i starts transport; an outstanding DMA retires on ready even
//     when the pump stops. Overlapping CPU tokens wait for retirement.
//   * an out byte is committed to the wire (out_valid_o/out_d_o) only once
//     captured from RAM at the send step, and is retired by the peer's ack,
//     so two independent engine clocks cannot re-present a stale byte.
//   * an in byte is latched into the buffer and consumed (RAM write, ack) on
//     a later pass; a pending transfer consumes before an armed ALT guard.

`default_nettype none

module link_port #(
    parameter [1:0] LINK_IDX = 2'd0
)(
    input  wire        clk_i,
    input  wire        rst_i,        // synchronous, active-high

    // CPU -> engine token, already routed to this link. cmd_out_i selects
    // which of the link's two channels the token targets (1 = out/TX).
    input  wire        cmd_valid_i,
    input  wire        cmd_out_i,
    input  wire [2:0]  cmd_op_i,     // 1=PerformIO 2=Enable 3=StatusEnquiry
                                     // 4=ResetRequest 5=AckRun 6=AckReady
    input  wire [31:0] cmd_pri_i,
    input  wire [31:0] cmd_ptr_i,
    input  wire [31:0] cmd_cnt_i,
    output reg         cmd_done_o,
    output reg  [2:0]  cmd_reply_o,  // 2=ReadyRequest 3=ReadyFALSE 4=AckReset

    // the channel numbers this port owns, derived from LINK_IDX
    output wire [2:0]  hc_out_o,
    output wire [2:0]  hc_in_o,

    // transport pump
    input  wire        step_i,        // pulse: advance one transport pass
    input  wire        handover_i,   // RAM drained: discard obsolete protocol state
    input  wire        boot_active_i, // boot receiver owns the lanes/RAM port
    output wire        active_o,      // this link can make progress this cycle
    output wire        busy_o,        // requested or pending event outstanding
    output wire        rx_busy_o,     // i_rdy: a byte is buffered in the RX path
                                      // (fresh wire byte or retained loser byte)

    // out-channel RAM read arbitration (engine picks the lowest link index)
    output wire        send_req_o,    // out channel wants a RAM read this cycle
    output wire [31:0] send_ptr_o,
    input  wire        send_start_i,  // capture ownership at DMA launch
    input  wire        cons_start_i,
    input  wire        send_grant_i,  // engine granted this link the read
    input  wire [31:0] ram_rdata_i,   // read data from the engine RAM port

    // in-channel RAM write arbitration (engine picks the lowest link index)
    output wire        cons_req_o,    // in channel has a byte to capture/store
    input  wire        cons_grant_i,
    output wire [31:0] cons_waddr_o,
    output wire [3:0]  cons_wbe_o,
    output wire [31:0] cons_wdata_o,

    // pending eng -> CPU events (one per channel)
    output wire        out_evt_valid_o,
    output wire [2:0]  out_evt_o,     // 1=RunRequest 2=ReadyRequest
    output wire        out_evt_pri0_o,
    output wire        in_evt_valid_o,
    output wire [2:0]  in_evt_o,
    output wire        in_evt_pri0_o,

    // parallel link lanes (non-boot path)
    input  wire [7:0]  in_d_i,
    input  wire        in_valid_i,
    output wire        in_ack_o,
    output wire [7:0]  out_d_o,
    output wire        out_valid_o,
    input  wire        out_ack_i,

    // boot-retained inbound byte: latched by the central boot block while
    // another link owns the bootstrap. The normal in-channel path consumes
    // it once boot has released the lanes, then pulses boot_ret_ack_o so the
    // boot block can drop the retained copy.
    input  wire        boot_ret_valid_i,
    input  wire [7:0]  boot_ret_d_i,
    output wire        boot_ret_ack_o,

    // testhardchan channel-stack access (undocumented test group; gated by
    // the core's INCLUDE_TEST_OPS). cs_sel_i is the selected hard channel
    // (0..3 = this link's out/TX, 4..7 = in/RX); cs_we_i pulses a push of
    // cs_push_i into CountReg, shifting Ptr->DBuff and Count->Ptr. The
    // selected channel's old DBuffReg is returned on cs_dbuff_o (Harriman
    // Transputer Instruction Set Appendix, "#2D"). Only valid with no link
    // active, so it never races the transport.
    input  wire [2:0]  cs_sel_i,
    input  wire [31:0] cs_push_i,
    input  wire        cs_we_i,
    output wire [31:0] cs_dbuff_o
);

    // A PRI ALT chooses a CPU token before starting a byte operation.
    // Once selected, the memory sequence finishes before returning to ALT.
    // Hold one overlapping token until that sequence has retired; the CPU
    // waits for cmd_done_o before submitting another token.
    reg dma_busy;
    reg dma_out;
    reg token_pending;
    reg token_out;
    reg [2:0] token_op;
    reg [31:0] token_pri, token_ptr, token_cnt;
    // LinkInData is the first PRI ALT guard, ahead of a CPU input token.
    wire rx_arrival = step_i && !boot_active_i && !dma_busy && !i_rdy &&
                      (boot_ret_valid_i || in_valid_i);
    wire apply_cmd = !(rx_arrival && !(token_pending ? token_out : cmd_out_i)) &&
                     (token_pending || cmd_valid_i) &&
                     (!dma_busy || (dma_out != (token_pending ? token_out : cmd_out_i)));
    wire apply_out = token_pending ? token_out : cmd_out_i;
    wire [2:0] apply_op = token_pending ? token_op : cmd_op_i;
    wire [31:0] apply_pri = token_pending ? token_pri : cmd_pri_i;
    wire [31:0] apply_ptr = token_pending ? token_ptr : cmd_ptr_i;
    wire [31:0] apply_cnt = token_pending ? token_cnt : cmd_cnt_i;
    always @(posedge clk_i) begin
        if (rst_i || handover_i) begin
            dma_busy <= 1'b0;
            dma_out <= 1'b0;
            token_pending <= 1'b0;
            token_out <= 1'b0; token_op <= 3'd0;
            token_pri <= 32'd0; token_ptr <= 32'd0; token_cnt <= 32'd0;
        end else begin
            if (send_start_i || cons_start_i) begin
                dma_busy <= 1'b1;
                dma_out <= send_start_i;
            end
            if (!(send_start_i || cons_start_i) &&
                (send_grant_i || cons_grant_i)) dma_busy <= 1'b0;
            if (cmd_valid_i && ((dma_busy && (cmd_out_i == dma_out)) ||
                                (rx_arrival && !cmd_out_i))) begin
                token_pending <= 1'b1;
                token_out <= cmd_out_i; token_op <= cmd_op_i;
                token_pri <= cmd_pri_i; token_ptr <= cmd_ptr_i;
                token_cnt <= cmd_cnt_i;
            end else if (apply_cmd) token_pending <= 1'b0;
        end
    end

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

    assign hc_out_o = {1'b0, LINK_IDX};        // 0..3
    assign hc_in_o  = {1'b1, LINK_IDX};        // 4..7

    // out (TX) channel state
    /* verilator lint_off UNUSEDSIGNAL */
    reg [31:0] o_pri;   // only bit 0 (priority) is consulted; kept full width
    /* verilator lint_on UNUSEDSIGNAL */
    reg [31:0] o_ptr;   // PointerReg: transfer cursor (byte addr)
    reg [31:0] o_cnt;   // CountReg: bytes remaining
    reg [31:0] o_dbuff; // DataReg (DBuffReg): byte buffered to/from memory
    reg [2:0]  o_evt;   // pending event (0 = none)
    reg        o_req;   // requested (PerformIO armed)
    reg        o_rdy;   // can initiate a send
    reg [7:0]  o_byte;  // byte committed to the wire
    reg        o_ov;    // a committed byte is on the wire (awaiting ack)

    // in (RX) channel state
    /* verilator lint_off UNUSEDSIGNAL */
    reg [31:0] i_pri;   // only bit 0 (priority) is consulted; kept full width
    /* verilator lint_on UNUSEDSIGNAL */
    reg [31:0] i_ptr;
    reg [31:0] i_cnt;
    reg [31:0] i_dbuff; // DataReg (DBuffReg): byte buffered to/from memory
    reg [2:0]  i_evt;
    reg        i_req;
    reg        i_rdy;   // wire byte latched, un-acked
    reg        i_bootret; // i_rdy came from the boot-retained path, not the wire
    reg        i_en;    // armed ALT guard
    reg [7:0]  i_byte;  // latched byte

    // ------------------------------------------------------------------
    // wire side
    assign out_valid_o = o_ov;
    assign out_d_o     = o_byte;
    assign in_ack_o    = !boot_active_i && cons_grant_i;

    // testhardchan channel-stack access: which of this link's two channels is
    // selected (cs_sel_i[1:0] = LINK_IDX, cs_sel_i[2] = direction).
    wire cs_sel_out = (cs_sel_i[1:0] == LINK_IDX) && (cs_sel_i[2] == 1'b0);
    wire cs_sel_in  = (cs_sel_i[1:0] == LINK_IDX) && (cs_sel_i[2] == 1'b1);
    assign cs_dbuff_o = cs_sel_in ? i_dbuff : o_dbuff;

    // combinational RAM read/write views for the engine's second RAM port
    // An already-requested input can capture a fresh wire byte and launch
    // its write on the same edge. rx_arrival requires a permitted pump and
    // an empty, idle buffer; the token exclusions below preserve PRI ALT's
    // command ordering. The engine latches this payload at cons_start_i,
    // while the normal RX capture keeps the byte here until cons_grant_i.
    // ACK therefore still follows memory completion. Retained boot bytes
    // keep their separate capture/ack path and never take this bypass.
    wire fresh_rx_cons = rx_arrival && !boot_ret_valid_i;
    wire [7:0] cons_byte = i_rdy ? i_byte : in_d_i;
    assign send_req_o   = !cmd_valid_i && !token_pending && (o_evt == EVT_NONE) && o_req && o_rdy && (o_cnt != 32'd0);
    assign send_ptr_o   = o_ptr;
    assign cons_req_o   = !cmd_valid_i && !token_pending && (i_evt == EVT_NONE) && i_req && (i_rdy || fresh_rx_cons);
    assign cons_waddr_o = i_ptr;
    assign cons_wbe_o   = 4'h1 << i_ptr[1:0];
    assign cons_wdata_o = {24'h0, cons_byte} << (8 * i_ptr[1:0]);

    // a retained boot byte is taken into the in buffer on the pump that
    // latches it; the combinational ack clears the boot block's latch then.
    assign boot_ret_ack_o = step_i && !boot_active_i && !dma_busy &&
                            !apply_cmd && !i_rdy && boot_ret_valid_i;

    // pending events
    assign out_evt_valid_o = (o_evt != EVT_NONE);
    assign out_evt_o       = o_evt;
    assign out_evt_pri0_o  = o_pri[0];
    assign in_evt_valid_o  = (i_evt != EVT_NONE);
    assign in_evt_o        = i_evt;
    assign in_evt_pri0_o   = i_pri[0];

    // active: this link can make progress this cycle. A retained boot byte
    // counts too, so the CPU pumps the engine to move it into the buffer.
    reg act, bsy;
    always @* begin
        act = ((o_evt == EVT_NONE) && o_req && o_rdy) ||
              ((i_evt == EVT_NONE) && i_req && i_rdy) ||
              ((i_evt == EVT_NONE) && i_en && i_rdy) ||
              (in_valid_i && !i_rdy) ||
              (boot_ret_valid_i && !i_rdy);
        bsy = o_req || i_req || (o_evt != EVT_NONE) || (i_evt != EVT_NONE);
    end
    assign active_o = act;
    assign busy_o   = bsy;
    assign rx_busy_o = i_rdy;

    // ------------------------------------------------------------------
    always @(posedge clk_i) begin
        if (rst_i) begin
            o_pri  <= 32'h0; o_ptr <= 32'h0; o_cnt <= 32'h0; o_dbuff <= 32'h0;
            o_evt  <= EVT_NONE; o_req <= 1'b0; o_rdy <= 1'b1;
            o_byte <= 8'h0;  o_ov  <= 1'b0;
            i_pri  <= 32'h0; i_ptr <= 32'h0; i_cnt <= 32'h0; i_dbuff <= 32'h0;
            i_evt  <= EVT_NONE; i_req <= 1'b0; i_rdy <= 1'b0;
            i_en   <= 1'b0;  i_byte <= 8'h0; i_bootret <= 1'b0;
            cmd_done_o  <= 1'b0;
            cmd_reply_o <= 3'd0;
        end else begin
            cmd_done_o <= 1'b0;

            // The boot receiver owns the RX lanes while boot_active: drop any
            // *fresh wire* byte this port had latched into its one-byte buffer
            // before the boot re-arm. The boot block re-reads that byte
            // directly from the lane (the peer holds it until it is acked), so
            // keeping a shadow copy would deliver the byte twice - once as the
            // bootstrap control byte and again as the first byte of the next
            // hard-channel in (FINDINGS F43).
            //
            // A byte that arrived via the boot-retained path (i_bootret) is a
            // *loser* byte: it was pulled off a non-winning link with NO ack
            // while the bootstrap owned the fabric, and it must stay buffered
            // (and unacked on the wire) until a later normal `in` consumes it
            // (t425.pdf 3.5). Dropping it here would let link_boot re-read the
            // still-valid wire byte as a new bootstrap control byte and boot
            // the node a second time (FINDINGS F44).
            if (boot_active_i && !i_bootret) begin
                i_rdy <= 1'b0;
            end

            // ---- CPU -> engine token ---------------------------------
            if (apply_cmd) begin
                cmd_done_o <= 1'b1;
                case (apply_op)
                    OP_PERFORM: begin
                        if (apply_out) begin
                            o_pri <= apply_pri;
                            o_ptr <= apply_ptr;
                            o_cnt <= apply_cnt;
                            o_req <= 1'b1;
                        end else begin
                            i_pri <= apply_pri;
                            i_ptr <= apply_ptr;
                            i_cnt <= apply_cnt;
                            i_req <= 1'b1;
                        end
                    end
                    OP_ENABLE: begin
                        // only LinkIn carries an ALT guard (t414b.occ); an
                        // Enable on an out link has no handler and no effect
                        if (apply_out) begin
                            o_pri <= apply_pri;
                        end else begin
                            i_pri <= apply_pri;
                            i_en  <= 1'b1;
                        end
                    end
                    OP_STATUS: begin
                        // enquiry supersedes any pending wake and disarms
                        // Enable; an out link has no enquiry handler and
                        // answers ReadyFALSE (docs/reference-errata.md)
                        if (apply_out) begin
                            o_pri <= apply_pri;
                            o_evt <= EVT_NONE;
                            cmd_reply_o <= REPLY_FALSE;
                        end else begin
                            i_pri <= apply_pri;
                            i_evt <= EVT_NONE;
                            i_en  <= 1'b0;
                            cmd_reply_o <= i_rdy ? REPLY_READY : REPLY_FALSE;
                        end
                    end
                    OP_RESET: begin
                        if (apply_out) begin
                            o_pri <= apply_pri;
                            o_evt <= EVT_NONE;
                            o_req <= 1'b0;
                            o_rdy <= 1'b1;
                            o_ov  <= 1'b0;
                        end else begin
                            i_pri <= apply_pri;
                            i_evt <= EVT_NONE;
                            i_req <= 1'b0;
                            i_en  <= 1'b0;
                            i_rdy <= 1'b0;
                            i_byte<= 8'h0;
                            i_bootret <= 1'b0;
                        end
                        cmd_reply_o <= REPLY_ACKRESET;
                    end
                    OP_ACK_RUN, OP_ACK_READY: begin
                        if (apply_out) o_evt <= EVT_NONE;
                        else           i_evt <= EVT_NONE;
                    end
                    default: ;
                endcase
            end

            // ---- per-byte ack retirement (not gated by our pump) -----
            // The peer's in_ack is a one-cycle pulse from its own engine
            // step, which need not align with ours, so sample it every
            // clock: retire the committed wire byte and re-arm the sender.
            if (!boot_active_i && o_ov && out_ack_i) begin
                o_ov  <= 1'b0;
                o_rdy <= 1'b1;
            end

            // ---- transport pass --------------------------------------
            if ((step_i || send_grant_i || cons_grant_i) && !boot_active_i) begin
                // out: finish when the last byte has been acked (o_rdy
                // re-armed with cnt==0) - golden's RunRequest point
                if (step_i && !apply_cmd && (o_evt == EVT_NONE) && o_req && o_rdy && (o_cnt == 32'd0)) begin
                    o_req <= 1'b0;
                    o_evt <= EVT_RUN;
                end
                if (send_grant_i) begin
                    // capture the byte and advance the cursor together, so a
                    // later ack can never re-present it (golden pump_one does
                    // rx_byte + ptr++ atomically)
                    o_byte <= ram_rdata_i[8*o_ptr[1:0] +: 8];
                    o_dbuff <= {24'h0, ram_rdata_i[8*o_ptr[1:0] +: 8]};
                    o_ptr  <= o_ptr + 32'd1;
                    o_cnt  <= o_cnt - 32'd1;
                    o_rdy  <= 1'b0;      // wait for the per-byte ack
                    o_ov   <= 1'b1;      // byte committed to the wire
                end

                // in: latch a wire byte (or a boot-retained byte) into the
                // empty buffer
                if (step_i && !dma_busy && !i_rdy && !apply_cmd) begin
                    if (boot_ret_valid_i) begin
                        i_byte <= boot_ret_d_i;
                        i_dbuff <= {24'h0, boot_ret_d_i};
                        i_rdy     <= 1'b1;
                        i_bootret <= 1'b1;
                    end else if (in_valid_i) begin
                        i_byte <= in_d_i;
                        i_dbuff <= {24'h0, in_d_i};
                        i_rdy     <= 1'b1;
                        i_bootret <= 1'b0;
                    end
                end

                // in: a pending transfer consumes bytes before an armed
                // guard can notify (t414b.occ 356-382)
                if (i_rdy && (i_evt == EVT_NONE)) begin
                    if (i_req) begin
                        if (cons_grant_i) begin
                            i_ptr <= i_ptr + 32'd1;
                            i_cnt <= i_cnt - 32'd1;
                            i_rdy <= 1'b0;
                            i_bootret <= 1'b0;
                            if (i_cnt == 32'd1) begin
                                i_req <= 1'b0;
                                i_evt <= EVT_RUN;
                            end
                        end
                    end else if (step_i && !apply_cmd && i_en) begin
                        i_en  <= 1'b0;
                        i_evt <= EVT_READY;
                    end
                end
            end

            // start handover runs only after the engine RAM transaction has
            // retired. Channel requests, events and queued CPU tokens belong
            // to the old program; low-page rendezvous words are memory and
            // are deliberately preserved by link_engine. START polls bytes
            // already received (Instruction Set Appendix section 2). Release
            // both fresh and retained shadows to the new bootstrap: no ACK
            // has been sent, so the sender still holds the original wire byte.
            if (handover_i) begin
                o_req <= 1'b0; o_evt <= EVT_NONE; o_rdy <= 1'b1;
                o_ov <= 1'b0;
                i_req <= 1'b0; i_evt <= EVT_NONE; i_en <= 1'b0;
                cmd_done_o <= 1'b0; cmd_reply_o <= 3'd0;
                i_rdy <= 1'b0;
                i_bootret <= 1'b0;
            end

            // testhardchan channel-stack push (undocumented test group). A
            // push shifts Count->Ptr->DBuff and injects cs_push_i at the top;
            // placed after the transport so it wins if both somehow fire (the
            // instruction is only valid with the link inactive).
            if (cs_we_i) begin
                if (cs_sel_out) begin
                    o_dbuff <= o_ptr;
                    o_ptr   <= o_cnt;
                    o_cnt   <= cs_push_i;
                end else if (cs_sel_in) begin
                    i_dbuff <= i_ptr;
                    i_ptr   <= i_cnt;
                    i_cnt   <= cs_push_i;
                end
            end
        end
    end

endmodule

`default_nettype wire
