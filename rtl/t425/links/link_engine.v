// link_engine - T425 hard-channel / link transport engine (Phase 4b; split
// into four physical link ports + central coordination in Phase 4d).
//
// One instance per core (mirrors the microcode's single engine process,
// t414b.occ LinkOut/LinkIn 264-401). It owns the eight hard channels:
//   hc 0..3 = LinkN Out (TX), hc 4..7 = LinkN In (RX), ports at
//   PORT_BASE + 4*hc (0x80000000..0x8000001C).
//
// Since Phase 4d the per-link transport lives in `link_port` (one instance
// per physical link, parameterised by LINK_IDX so its two hard-channel
// numbers and ALT scan positions are derived). This module is now the
// cross-link coordination around four link_port instances:
//   * route the CPU token to the addressed link;
//   * arbitrate the single engine RAM port (at most one out send read and one
//     in consume write per transport pass; lowest link index wins, matching
//     the golden model's channel 0..7 scan);
//   * scan the eight channels' pending events in channel order for the two
//     scheduler priorities;
//   * mux the boot receiver over the lanes and RAM port while it is active.
//
// It is a SECOND RAM master: the out channels read transfer data from RAM
// and the in channels write it back, using e_* ports that never touch the
// CPU write trace channel (transport-internal, like timer firings).
//
// CPU interface (t414b.occ 986-990 HardChannelInputOutputAction and 632-665
// HandleChannelRequest):
//   - cmd_* submits one CPU token. A selected memory operation can delay
//     cmd_done_o; the CPU waits for it before using cmd_reply_o or issuing
//     another token (StatusEnquiry / ResetRequest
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
    // T425 3.8/3.9: Analyse inhibits new output data reads. An issued
    // transaction and its buffered byte retain ownership through ready/ACK;
    // input writes continue. HaltOnError does not inhibit the link engine.
    input  wire        analyse_i,

    // CPU -> engine token channel
    input  wire        cmd_valid_i,
    input  wire [2:0]  cmd_hc_i,
    input  wire [2:0]  cmd_op_i,     // 1=PerformIO 2=Enable 3=StatusEnquiry
                                     // 4=ResetRequest 5=AckRun 6=AckReady
    input  wire [31:0] cmd_pri_i,
    input  wire [31:0] cmd_ptr_i,
    input  wire [31:0] cmd_cnt_i,
    output wire        cmd_done_o,
    output reg  [2:0]  cmd_reply_o,  // 2=ReadyRequest 3=ReadyFALSE 4=AckReset

    // transport pump
    input  wire        step_i,       // pulse: advance one transport pass
    output wire        dma_idle_o,   // no latched transport or boot RAM request
    output wire        active_o,     // combinational: some channel can progress
    output wire        busy_o,       // requested or pending event outstanding

    // boot-from-link receiver (Phase 4d; t425.pdf 3.5/3.6). Boot holds the
    // CPU via boot_done_o. A re-arm first drains any accepted RAM transaction,
    // then the receiver owns the RX lanes, peek-reply TX lane and RAM port.
    input  wire        boot_en_i,
    // start (0x1FF): lower boot_done_o immediately, drain the current RAM
    // transaction, then re-arm the receiver and discard old channel requests.
    input  wire        boot_rearm_i,
    output wire        boot_done_o,
    output wire [31:0] boot_wptr_o,
    output wire [31:0] boot_iptr_o,  // boot load/entry base (F17)
    output wire [1:0]  boot_link_o,  // bootstrapping link (FINDINGS F12)

    // pending engine -> CPU events, per priority
    output wire        pend0_valid_o,
    output wire [2:0]  pend0_hc_o,
    output wire [2:0]  pend0_tok_o,  // 1=RunRequest 2=ReadyRequest
    output wire        pend1_valid_o,
    output wire [2:0]  pend1_hc_o,
    output wire [2:0]  pend1_tok_o,

    // reserved low-page register ports (stage B1; docs/architecture.md).
    // CPU -> engine: the core FSM reads/writes the eight link channel words
    // (#00..#1C) here; single-cycle, no ready handshake (combinational read,
    // synchronous write). reg_valid_i qualifies any access this cycle.
    input  wire        reg_valid_i,
    input  wire        reg_wr_i,
    input  wire [2:0]  reg_hc_i,
    input  wire [31:0] reg_wdata_i,
    input  wire [3:0]  reg_wbe_i,
    output wire [31:0] reg_rdata_o,
    // Private asynchronous view for an already-owned CPU transfer. It
    // shares storage with the live read and has no request/write side effects.
    input  wire [2:0]  completion_hc_i,
    output wire [31:0] completion_rdata_o,
    // engine -> core: the boot receiver's peek/poke of the core bank
    // (#20..#6F) is routed out through this port.
    output wire        core_reg_we_o,
    output wire [31:0] core_reg_addr_o,
    output wire [3:0]  core_reg_wbe_o,
    output wire [31:0] core_reg_wdata_o,
    input  wire [31:0] core_reg_rdata_i,

    // testhardchan channel-stack access (undocumented test group; gated in
    // the core by INCLUDE_TEST_OPS). Routed to the link port owning the
    // selected hard channel; returns that channel's DBuffReg.
    input  wire [2:0]  cs_sel_i,
    input  wire [31:0] cs_push_i,
    input  wire        cs_we_i,
    output wire [31:0] cs_dbuff_o,

    // shared memif master port (stage B2). The boot receiver and the
    // hard-channel transport are muxed onto it; a low-page (#00..#6F)
    // boot access is answered locally and never presented to the bus.
    output wire        mem_req_o,
    output wire [31:0] mem_addr_o,
    output wire        mem_wr_o,
    output wire [3:0]  mem_wbe_o,
    output wire [31:0] mem_wdata_o,
    input  wire        mem_ready_i,
    input  wire [31:0] mem_rdata_i,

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

    localparam [2:0] EVT_NONE = 3'd0;

    integer k;

    // ------------------------------------------------------------------
    // link-channel word bank (#80000000..#8000001C, stage B1). These eight
    // rendezvous words are owned by the engine and never appear on the CPU
    // memory bus: the core FSM reaches them through reg_* (CPU -> engine),
    // and the boot receiver's peek/poke reaches them locally. Layout matches
    // the hard-channel numbering: hc 0..3 = LinkN Out (+0), hc 4..7 = LinkN
    // In (+16); idle is NotProcess.p (0x80000000).
    // Logical word view; actual storage is four independently arbitrated
    // byte banks below. Read ports remain combinational and unchanged.
    wire [31:0] link_word [0:7];

    assign reg_rdata_o = link_word[reg_hc_i];
    assign completion_rdata_o = link_word[completion_hc_i];

    // ------------------------------------------------------------------
    // flat link ports into arrays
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
    // CPU token -> addressed link port
    wire       lp_cmd_out = ~cmd_hc_i[2];
    wire [3:0] lp_cmd_valid;
    assign lp_cmd_valid[0] = cmd_valid_i && transport_run && (cmd_hc_i[1:0] == 2'd0);
    assign lp_cmd_valid[1] = cmd_valid_i && transport_run && (cmd_hc_i[1:0] == 2'd1);
    assign lp_cmd_valid[2] = cmd_valid_i && transport_run && (cmd_hc_i[1:0] == 2'd2);
    assign lp_cmd_valid[3] = cmd_valid_i && transport_run && (cmd_hc_i[1:0] == 2'd3);

    reg [1:0] cmd_link_r;   // owner of the in-flight token (reply routing)
    always @(posedge clk_i)
        if (rst_i)              cmd_link_r <= 2'd0;
        else if (cmd_valid_i)   cmd_link_r <= cmd_hc_i[1:0];

    wire [3:0] lp_cmd_done;
    wire [2:0] lp_cmd_reply [0:3];
    assign cmd_done_o = lp_cmd_done[0] | lp_cmd_done[1] |
                        lp_cmd_done[2] | lp_cmd_done[3];
    always @* begin
        case (cmd_link_r)
            2'd0:    cmd_reply_o = lp_cmd_reply[0];
            2'd1:    cmd_reply_o = lp_cmd_reply[1];
            2'd2:    cmd_reply_o = lp_cmd_reply[2];
            default: cmd_reply_o = lp_cmd_reply[3];
        endcase
    end

    // ------------------------------------------------------------------
    // per-link instantiation (four physical links)
    wire [2:0]  lp_hc_out    [0:3];
    wire [2:0]  lp_hc_in     [0:3];
    wire [3:0]  lp_active;
    wire [3:0]  lp_busy;
    wire [3:0]  lp_rx_busy;   // each port's i_rdy (byte buffered in RX path)
    wire [3:0]  lp_send_req;
    wire [31:0] lp_send_ptr  [0:3];
    wire [3:0]  lp_send_grant;
    wire [3:0]  lp_cons_req;
    wire [3:0]  lp_cons_grant;
    wire [31:0] lp_cons_waddr[0:3];
    wire [3:0]  lp_cons_wbe  [0:3];
    wire [31:0] lp_cons_wdata[0:3];
    wire [3:0]  lp_o_evt_valid;
    wire [2:0]  lp_o_evt      [0:3];
    wire [3:0]  lp_o_evt_pri0;
    wire [3:0]  lp_i_evt_valid;
    wire [2:0]  lp_i_evt      [0:3];
    wire [3:0]  lp_i_evt_pri0;
    wire [31:0] lp_cs_dbuff   [0:3];
    wire [7:0]  lp_out_d      [0:3];
    wire [3:0]  lp_out_valid;
    wire [3:0]  lp_in_ack;
    wire [3:0]  lp_ret_ack;

    // The parallel TX interface has completion (ACK), but no capture strobe.
    // LinkOutData commits a byte separately from LinkOutAck (t414b.occ
    // LinkOut 264-320); the serializer holds TX data through the wire ACK.
    // Once offered, a byte cannot be withdrawn merely because start changes
    // its producer. Preserve one such byte per port through its ACK, whether
    // the serializer has captured it already or is still about to do so.
    reg [3:0]  wire_hold_valid;
    reg [7:0]  wire_hold_data [0:3];
    reg [3:0]  wire_retiring;
    reg        stop_seen;
    wire       first_stop = transport_stop && !stop_seen;
    wire [3:0] wire_offer;
    wire [3:0] wire_capture;
    // ResetRequest changes logical ready/requested in LinkOut (t414b.occ
    // 282-291); it does not retract a byte already offered to LinkOutData.
    // Remember a reset token deferred by DMA so the subsequently offered byte
    // is protected on the edge the port finally applies that token.
    reg [3:0] reset_wire_pending;
    wire [3:0] reset_wire_token;
    integer rw;
    always @(posedge clk_i) begin
        if (rst_i || handover_commit) begin
            reset_wire_pending <= 4'd0;
        end else begin
            for (rw = 0; rw < 4; rw = rw + 1) begin
                if (reset_wire_token[rw])
                    reset_wire_pending[rw] <= 1'b1;
                else if (lp_cmd_done[rw] && (lp_cmd_reply[rw] == 3'd4))
                    reset_wire_pending[rw] <= 1'b0;
            end
        end
    end
    wire [7:0] wire_candidate [0:3];
    wire [3:0] producer_ack;
    wire [3:0] tx_valid;
    wire [7:0] tx_data [0:3];
    integer wi;
    always @(posedge clk_i) begin
        if (rst_i) begin
            wire_hold_valid <= 4'd0;
            wire_retiring <= 4'd0;
            stop_seen <= 1'b0;
            for (wi = 0; wi < 4; wi = wi + 1)
                wire_hold_data[wi] <= 8'd0;
        end else begin
            stop_seen <= transport_stop;
            for (wi = 0; wi < 4; wi = wi + 1) begin
                // Registered producers sample the old ACK on this edge. Keep
                // a one-cycle gap before exposing the next producer's byte.
                wire_retiring[wi] <= wire_hold_valid[wi] && out_ack[wi];
                if (wire_hold_valid[wi] && out_ack[wi])
                    wire_hold_valid[wi] <= 1'b0;
                else if (wire_capture[wi]) begin
                    wire_hold_valid[wi] <= 1'b1;
                    wire_hold_data[wi] <= wire_candidate[wi];
                end
            end
        end
    end

    // transport read data (low-page answered locally; see the decode below)
    wire [31:0] t_rdata;

    genvar gi;
    generate
    for (gi = 0; gi < 4; gi = gi + 1) begin : g_link
        assign wire_candidate[gi] = boot_active ? b_out_d[gi] : lp_out_d[gi];
        assign reset_wire_token[gi] = lp_cmd_valid[gi] && lp_cmd_out &&
                                      (cmd_op_i == 3'd4);
        // Keep the offer independent of ACK: a parallel bootstrap receiver
        // can acknowledge combinationally from valid. On the stopping edge,
        // an acknowledged byte retires with its producer; only an unacked
        // offer needs saving across the producer reset.
        assign wire_offer[gi] = (first_stop ||
                                  (transport_run && (reset_wire_token[gi] ||
                                                     reset_wire_pending[gi]))) &&
                                  !wire_hold_valid[gi] &&
                                  !wire_retiring[gi] &&
                                  (boot_active ? b_out_v[gi] : lp_out_valid[gi]);
        assign wire_capture[gi] = wire_offer[gi] && !out_ack[gi];
        // The saved byte's ACK belongs to neither of the new producers.
        assign producer_ack[gi] = out_ack[gi] && !wire_hold_valid[gi] &&
                                   !wire_retiring[gi];
        assign tx_valid[gi] = wire_hold_valid[gi] || wire_offer[gi] ||
                             (!wire_retiring[gi] &&
                              (boot_active ? (b_out_v[gi] && !rearm_request) :
                                             (lp_out_valid[gi] && !transport_stop)));
        assign tx_data[gi] = wire_hold_valid[gi] ? wire_hold_data[gi] :
                                                 wire_candidate[gi];
        // Offer a loser arriving on the re-arm edge to the port. The port
        // captures it only under handover_i; keeping this candidate independent
        // of memory completion avoids a ready -> activity -> request loop.
        // Normal RX is disabled while boot_active, and raw in_valid already
        // contributes to activity, so an early candidate cannot consume data.
        wire handover_loser = boot_active && boot_chosen &&
                              (boot_link_o != gi[1:0]) && in_valid[gi] &&
                              !lp_rx_busy[gi];
        link_port #(.LINK_IDX(gi[1:0])) u_port (
            .clk_i           (clk_i),
            .rst_i           (rst_i),
            .cmd_valid_i     (lp_cmd_valid[gi]),
            .cmd_out_i       (lp_cmd_out),
            .cmd_op_i        (cmd_op_i),
            .cmd_pri_i       (cmd_pri_i),
            .cmd_ptr_i       (cmd_ptr_i),
            .cmd_cnt_i       (cmd_cnt_i),
            .cmd_done_o      (lp_cmd_done[gi]),
            .cmd_reply_o     (lp_cmd_reply[gi]),
            .hc_out_o        (lp_hc_out[gi]),
            .hc_in_o         (lp_hc_in[gi]),
            .step_i          (step_i && transport_run),
            .handover_i      (handover_commit),
            .boot_active_i   (boot_active),
            .active_o        (lp_active[gi]),
            .busy_o          (lp_busy[gi]),
            .rx_busy_o       (lp_rx_busy[gi]),
            .send_req_o      (lp_send_req[gi]),
            .send_ptr_o      (lp_send_ptr[gi]),
            .send_start_i    ((ts == TS_IDLE) && step_i && transport_run &&
                              send_valid && (send_sel == gi[1:0])),
            .cons_start_i    (transport_run && cons_valid && (cons_sel == gi[1:0]) &&
                              (((ts == TS_IDLE) && step_i && !send_valid) ||
                               ((ts == TS_SEND) && t_ready))),
            .send_grant_i    (lp_send_grant[gi]),
            .ram_rdata_i     (t_rdata),
            .cons_req_o      (lp_cons_req[gi]),
            .cons_grant_i    (lp_cons_grant[gi]),
            .cons_waddr_o    (lp_cons_waddr[gi]),
            .cons_wbe_o      (lp_cons_wbe[gi]),
            .cons_wdata_o    (lp_cons_wdata[gi]),
            .out_evt_valid_o (lp_o_evt_valid[gi]),
            .out_evt_o       (lp_o_evt[gi]),
            .out_evt_pri0_o  (lp_o_evt_pri0[gi]),
            .in_evt_valid_o  (lp_i_evt_valid[gi]),
            .in_evt_o        (lp_i_evt[gi]),
            .in_evt_pri0_o   (lp_i_evt_pri0[gi]),
            .in_d_i          (in_d[gi]),
            .in_valid_i      (in_valid[gi]),
            .in_ack_o        (lp_in_ack[gi]),
            .out_d_o         (lp_out_d[gi]),
            .out_valid_o     (lp_out_valid[gi]),
            .out_ack_i       (producer_ack[gi]),
            .boot_ret_valid_i(boot_ret_valid[gi] || handover_loser),
            .boot_ret_d_i    (boot_ret_valid[gi] ? boot_ret_d[8*gi +: 8] : in_d[gi]),
            .boot_ret_ack_o  (lp_ret_ack[gi]),
            .cs_sel_i        (cs_sel_i),
            .cs_push_i       (cs_push_i),
            .cs_we_i         (cs_we_i),
            .cs_dbuff_o      (lp_cs_dbuff[gi])
        );
    end
    endgenerate

    // testhardchan read mux: the selected link port returns its selected
    // channel's DBuffReg (cs_sel_i[1:0] = link index).
    assign cs_dbuff_o = lp_cs_dbuff[cs_sel_i[1:0]];

    // active while any link can progress, or while a transport memif
    // transfer is still in flight (so the CPU keeps pumping it to ready)
    assign active_o = lp_active[0] | lp_active[1] | lp_active[2] | lp_active[3] |
                      (ts != TS_IDLE);
    assign dma_idle_o = (ts == TS_IDLE) && !boot_active;
    assign busy_o   = lp_busy[0]   | lp_busy[1]   | lp_busy[2]   | lp_busy[3];

    // ------------------------------------------------------------------
    // cross-link RAM-port arbitration: at most one out send (RAM read) and
    // one in consume (RAM write) per transport pass; lowest link index wins.
    // The golden model processes channels 0..7 in order, so lowest index
    // reproduces that ordering.
    reg        send_valid;
    reg [1:0]  send_sel;
    reg        cons_valid;
    reg [1:0]  cons_sel;
    always @* begin
        send_valid = 1'b0; send_sel = 2'd0;
        for (k = 3; k >= 0; k = k - 1)
            if (lp_send_req[k] && !analyse_i) begin
                send_valid = 1'b1;
                send_sel   = k[1:0];
            end
        cons_valid = 1'b0; cons_sel = 2'd0;
        for (k = 3; k >= 0; k = k - 1)
            if (lp_cons_req[k]) begin
                cons_valid = 1'b1;
                cons_sel   = k[1:0];
            end
    end

    // ------------------------------------------------------------------
    // transport memif master (stage B2): one single-outstanding transfer at
    // a time. A send read is issued first, then a pending in-channel write.
    // step_i starts a transfer; the request and identity stay latched until
    // ready, even with the pump stopped. A handover suppresses new starts and
    // the chained input write without cancelling the current transaction.
    localparam [1:0] TS_IDLE = 2'd0,
                     TS_SEND = 2'd1,
                     TS_CONS = 2'd2;
    reg [1:0]  ts;
    reg        t_wr_r;
    reg [31:0] t_addr_r;
    reg [3:0]  t_wbe_r;
    reg [31:0] t_wdata_r;
    reg [1:0]  t_sel_r;

    always @(posedge clk_i) begin
        if (rst_i) begin
            ts      <= TS_IDLE;
            t_wr_r  <= 1'b0;
            t_addr_r<= 32'h0;
            t_wbe_r <= 4'h0;
            t_wdata_r<= 32'h0;
            t_sel_r <= 2'd0;
        end else begin
            case (ts)
                TS_IDLE: begin
                    if (step_i && transport_run && send_valid) begin
                        ts       <= TS_SEND;
                        t_wr_r   <= 1'b0;
                        t_addr_r <= lp_send_ptr[send_sel];
                        t_wbe_r  <= 4'h0;
                        t_wdata_r<= 32'h0;
                        t_sel_r  <= send_sel;
                    end else if (step_i && transport_run && cons_valid) begin
                        ts       <= TS_CONS;
                        t_wr_r   <= 1'b1;
                        t_addr_r <= lp_cons_waddr[cons_sel];
                        t_wbe_r  <= lp_cons_wbe[cons_sel];
                        t_wdata_r<= lp_cons_wdata[cons_sel];
                        t_sel_r  <= cons_sel;
                    end
                end
                TS_SEND: begin
                    if (t_ready) begin
                        // a pending in-channel write is serviced next
                        if (transport_run && cons_valid) begin
                            ts       <= TS_CONS;
                            t_wr_r   <= 1'b1;
                            t_addr_r <= lp_cons_waddr[cons_sel];
                            t_wbe_r  <= lp_cons_wbe[cons_sel];
                            t_wdata_r<= lp_cons_wdata[cons_sel];
                            t_sel_r  <= cons_sel;
                        end else begin
                            ts <= TS_IDLE;
                        end
                    end
                end
                TS_CONS: begin
                    if (t_ready) ts <= TS_IDLE;
                end
                default: ts <= TS_IDLE;
            endcase
        end
    end

    // the FSM drives the bus only for the transport; the boot receiver
    // overrides it below while boot_active.
    wire        t_req   = (ts != TS_IDLE);
    wire        t_wr    = t_wr_r;
    wire [31:0] t_addr  = t_addr_r;
    wire [3:0]  t_wbe   = t_wbe_r;
    wire [31:0] t_wdata = t_wdata_r;

    // transport low-page decode (stage B1/B2; FINDINGS F41): an engine DMA
    // access to #00..#1C is a link word and #20..#6F a core register. Both are
    // the processor RAM page on real silicon and the link engine reaches it
    // through the same memory, so answer them locally (like the CPU decode)
    // rather than sending them to mem_bram. One cycle, no bus.
    wire        t_link  = ((t_addr - 32'h80000000) < 32'h20);
    wire        t_core  = ((t_addr - 32'h80000020) < 32'h50);
    wire        t_low   = t_link | t_core;
    wire [31:0] t_local_rdata = t_core ? core_reg_rdata_i
                              : t_link ? link_word[t_addr[4:2]]
                                       : mem_rdata_i;
    wire        t_ready = t_low ? 1'b1 : mem_ready_i;
    assign      t_rdata = t_low ? t_local_rdata : mem_rdata_i;

    // a grant returns to the owning link port on the ready cycle, so the
    // port captures the read byte / advances its cursor exactly once.
    assign lp_send_grant[0] = (ts == TS_SEND) && (t_sel_r == 2'd0) && t_ready;
    assign lp_send_grant[1] = (ts == TS_SEND) && (t_sel_r == 2'd1) && t_ready;
    assign lp_send_grant[2] = (ts == TS_SEND) && (t_sel_r == 2'd2) && t_ready;
    assign lp_send_grant[3] = (ts == TS_SEND) && (t_sel_r == 2'd3) && t_ready;
    assign lp_cons_grant[0] = (ts == TS_CONS) && (t_sel_r == 2'd0) && t_ready;
    assign lp_cons_grant[1] = (ts == TS_CONS) && (t_sel_r == 2'd1) && t_ready;
    assign lp_cons_grant[2] = (ts == TS_CONS) && (t_sel_r == 2'd2) && t_ready;
    assign lp_cons_grant[3] = (ts == TS_CONS) && (t_sel_r == 2'd3) && t_ready;

    // ------------------------------------------------------------------
    // pending events: gather each port's two channel events into the
    // eight-channel order (out port LINK_IDX -> channel LINK_IDX, in port
    // LINK_IDX -> channel 4+LINK_IDX). The channel number reported for each
    // entry comes from the port's derived hc_* outputs, so link_engine holds
    // no per-link constants; the gather indices are elaboration-constant.
    wire       ev_v   [0:7];
    wire [2:0] ev_tok [0:7];
    wire       ev_p0  [0:7];
    wire [2:0] ev_hc  [0:7];

    genvar gk;
    generate
    for (gk = 0; gk < 4; gk = gk + 1) begin : g_ev
        assign ev_v  [gk]     = lp_o_evt_valid[gk];
        assign ev_tok[gk]     = lp_o_evt[gk];
        assign ev_p0 [gk]     = lp_o_evt_pri0[gk];
        assign ev_hc [gk]     = lp_hc_out[gk];
        assign ev_v  [gk + 4] = lp_i_evt_valid[gk];
        assign ev_tok[gk + 4] = lp_i_evt[gk];
        assign ev_p0 [gk + 4] = lp_i_evt_pri0[gk];
        assign ev_hc [gk + 4] = lp_hc_in[gk];
    end
    endgenerate

    reg        p0v, p1v;
    reg [2:0]  p0hc, p1hc, p0tok, p1tok;
    always @* begin
        p0v = 1'b0; p0hc = 3'd0; p0tok = EVT_NONE;
        p1v = 1'b0; p1hc = 3'd0; p1tok = EVT_NONE;
        for (k = 7; k >= 0; k = k - 1)
            if (ev_v[k]) begin
                if (ev_p0[k] == 1'b0) begin
                    p0v = 1'b1; p0hc = ev_hc[k]; p0tok = ev_tok[k];
                end else begin
                    p1v = 1'b1; p1hc = ev_hc[k]; p1tok = ev_tok[k];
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
    // boot receiver (Phase 4d): the single central boot block per core. It
    // owns all four RX lanes, the peek-reply TX lane of the link it commits
    // to, and the engine RAM port while boot_active. Bytes that arrive on
    // the other links are latched (retained) by the boot block and later
    // consumed through the normal in-channel path (boot_ret_*).
    // A start/re-arm is an ownership request, not an abort of the current
    // single-outstanding RAM transaction. Stop launching transport work at
    // once, retain its bus identity through ready, then reset the old channel
    // protocol state. Do not derive ownership from the CPU-facing done flag:
    // that flag must fall immediately so the restarted core stays held.
    reg         boot_owned;
    reg         rearm_pending;
    reg         boot_chosen; // the old bootstrap has accepted its control byte
    wire        receiver_done;
    wire        boot_acquire = boot_en_i && !receiver_done && !boot_owned;
    wire        rearm_request = boot_rearm_i || rearm_pending;
    wire        transport_stop = rearm_request || boot_acquire;
    wire        boot_active = boot_owned && boot_en_i && !receiver_done;
    wire        transport_run = !boot_active && !transport_stop;
    // A boot peek/poke/load already on the bus must also finish before its
    // receiver resets. On that ready edge, its write/byte ack still belongs
    // to the old transaction; all subsequent boot work starts from BsIdle.
    wire        handover_commit = (rearm_request || boot_acquire) &&
                                  (ts == TS_IDLE) &&
                                  (!boot_active || !b_req || b_done);
    assign boot_done_o = receiver_done && !rearm_request;
    always @(posedge clk_i) begin
        if (rst_i) begin
            boot_owned <= 1'b0;
            rearm_pending <= 1'b0;
            boot_chosen <= 1'b0;
        end else begin
            if (boot_rearm_i) rearm_pending <= 1'b1;
            if (handover_commit) begin
                boot_owned <= boot_en_i;
                rearm_pending <= 1'b0;
                boot_chosen <= 1'b0;
            end else if (!boot_en_i || receiver_done) begin
                boot_owned <= 1'b0;
            end
            if (!handover_commit && boot_active && (|b_in_ack))
                boot_chosen <= 1'b1;
        end
    end
    wire [7:0]  b_out_d   [0:3];
    wire        b_out_v   [0:3];
    wire [3:0]  b_in_ack;
    wire        b_req, b_wr;
    wire [31:0] b_addr, b_wdata;
    wire [3:0]  b_wbe;
    wire [3:0]  boot_ret_valid;
    wire [31:0] boot_ret_d;
    wire [3:0]  boot_ret_ack;
    assign boot_ret_ack[0] = lp_ret_ack[0];
    assign boot_ret_ack[1] = lp_ret_ack[1];
    assign boot_ret_ack[2] = lp_ret_ack[2];
    assign boot_ret_ack[3] = lp_ret_ack[3];

    // boot peek/poke low-page decode (stage B1/B2): #00..#1C are the engine's
    // own link words, #20..#6F the core register bank. Both are answered
    // locally and never reach the bus; everything else (>= MemStart) goes
    // through the shared memif master.
    wire [31:0] b_a    = b_addr;
    wire        b_link = ((b_a - 32'h80000000) < 32'h20);
    wire        b_core = ((b_a - 32'h80000020) < 32'h50);
    wire        b_low  = b_link | b_core;
    assign core_reg_we_o    = boot_active ? (b_core & b_wr)
                                          : (t_req & t_core & t_wr);
    assign core_reg_addr_o  = boot_active ? b_a     : t_addr;
    assign core_reg_wbe_o   = boot_active ? b_wbe   : t_wbe;
    assign core_reg_wdata_o = boot_active ? b_wdata : t_wdata;
    wire [31:0] b_local_rdata = b_core ? core_reg_rdata_i
                              : b_link ? link_word[b_a[4:2]]
                                       : mem_rdata_i;
    // a low-page access completes in the same cycle (register bank, no bus)
    wire        b_done  = b_low ? 1'b1 : mem_ready_i;
    wire [31:0] b_rdata = b_low ? b_local_rdata : mem_rdata_i;

    // Select one write before each byte-wide bank. Priority is per lane:
    // CPU, then boot, then DMA. Another lane may choose another source and
    // word address on the same edge. Do not replace this with a word-wide mux.
    // Bank writes deliberately have no reset guard, matching the old bank.
    genvar link_lane, link_word_index;
    generate
        for (link_lane = 0; link_lane < 4; link_lane = link_lane + 1) begin : g_link_byte_bank
`ifdef ALTERA_RESERVED_QIS
            // Keep this tiny multi-read bank out of dedicated block RAM.
            (* ramstyle = "logic" *)
`endif
            reg [7:0] mem [0:7];
            integer init_word;
            initial begin
                for (init_word = 0; init_word < 8; init_word = init_word + 1)
                    mem[init_word] = (link_lane == 3) ? 8'h80 : 8'h00;
            end

            reg write_enable;
            reg [2:0] write_address;
            reg [7:0] write_data;
            always @* begin
                write_enable = 1'b0;
                write_address = 3'd0;
                write_data = 8'd0;
                if (reg_valid_i && reg_wr_i && reg_wbe_i[link_lane]) begin
                    write_enable = 1'b1;
                    write_address = reg_hc_i;
                    write_data = reg_wdata_i[8*link_lane +: 8];
                end else if (boot_active && b_link && b_wr && b_wbe[link_lane]) begin
                    write_enable = 1'b1;
                    write_address = b_a[4:2];
                    write_data = b_wdata[8*link_lane +: 8];
                end else if (!boot_active && t_req && t_link && t_wr && t_ready && t_wbe[link_lane]) begin
                    write_enable = 1'b1;
                    write_address = t_addr[4:2];
                    write_data = t_wdata[8*link_lane +: 8];
                end
            end

            always @(posedge clk_i) begin
                if (write_enable) mem[write_address] <= write_data;
            end

            for (link_word_index = 0; link_word_index < 8; link_word_index = link_word_index + 1) begin : g_word_view
                assign link_word[link_word_index][8*link_lane +: 8] = mem[link_word_index];
            end
        end
    endgenerate

    link_boot #(
        .MEM_START (32'h80000070)
    ) boot (
        .clk_i       (clk_i),
        .rst_i       (rst_i),
        .boot_en_i   (boot_en_i),
        .boot_rearm_i(handover_commit),
        .boot_done_o (receiver_done),
        .boot_wptr_o (boot_wptr_o),
        .boot_iptr_o (boot_iptr_o),
        .boot_link_o (boot_link_o),
        .in_d0_i     (link0_in_d_i),   .in_valid0_i (link0_in_valid_i && boot_active),
        .in_ack0_o   (b_in_ack[0]),
        .in_d1_i     (link1_in_d_i),   .in_valid1_i (link1_in_valid_i && boot_active),
        .in_ack1_o   (b_in_ack[1]),
        .in_d2_i     (link2_in_d_i),   .in_valid2_i (link2_in_valid_i && boot_active),
        .in_ack2_o   (b_in_ack[2]),
        .in_d3_i     (link3_in_d_i),   .in_valid3_i (link3_in_valid_i && boot_active),
        .in_ack3_o   (b_in_ack[3]),
        .out_d0_o    (b_out_d[0]),     .out_valid0_o(b_out_v[0]),
        .out_ack0_i  (producer_ack[0] && !transport_stop),
        .out_d1_o    (b_out_d[1]),     .out_valid1_o(b_out_v[1]),
        .out_ack1_i  (producer_ack[1] && !transport_stop),
        .out_d2_o    (b_out_d[2]),     .out_valid2_o(b_out_v[2]),
        .out_ack2_i  (producer_ack[2] && !transport_stop),
        .out_d3_o    (b_out_d[3]),     .out_valid3_o(b_out_v[3]),
        .out_ack3_i  (producer_ack[3] && !transport_stop),
        .mem_req_o   (b_req),
        .mem_addr_o  (b_addr),
        .mem_wr_o    (b_wr),
        .mem_wbe_o   (b_wbe),
        .mem_wdata_o (b_wdata),
        .mem_ready_i (b_done),
        .mem_rdata_i (b_rdata),
        .ret_valid_o (boot_ret_valid),
        .ret_d_o     (boot_ret_d),
        .ret_ack_i   (boot_ret_ack),
        .port_rx_busy_i (lp_rx_busy)
    );

    // ------------------------------------------------------------------
    // engine memif master mux (stage B2): the boot receiver owns the port
    // while boot_active; otherwise the transport FSM does. A low-page access
    // (boot or transport) is answered locally and never reaches the bus.
    assign mem_req_o   = boot_active ? (b_req & ~b_low) : (t_req & ~t_low);
    assign mem_addr_o  = boot_active ? b_addr   : t_addr;
    assign mem_wr_o    = boot_active ? b_wr     : t_wr;
    assign mem_wbe_o   = boot_active ? b_wbe    : t_wbe;
    assign mem_wdata_o = boot_active ? b_wdata  : t_wdata;

    // ------------------------------------------------------------------
    // lane mux: boot receiver over the ports while it owns the link fabric
    assign link0_out_valid_o = tx_valid[0];
    assign link1_out_valid_o = tx_valid[1];
    assign link2_out_valid_o = tx_valid[2];
    assign link3_out_valid_o = tx_valid[3];

    assign link0_out_d_o = tx_data[0];
    assign link1_out_d_o = tx_data[1];
    assign link2_out_d_o = tx_data[2];
    assign link3_out_d_o = tx_data[3];

    assign link0_in_ack_o = boot_active ? (b_in_ack[0] &&
                                      (!rearm_request || (b_req && b_done)))
                                     : lp_in_ack[0];
    assign link1_in_ack_o = boot_active ? (b_in_ack[1] &&
                                      (!rearm_request || (b_req && b_done)))
                                     : lp_in_ack[1];
    assign link2_in_ack_o = boot_active ? (b_in_ack[2] &&
                                      (!rearm_request || (b_req && b_done)))
                                     : lp_in_ack[2];
    assign link3_in_ack_o = boot_active ? (b_in_ack[3] &&
                                      (!rearm_request || (b_req && b_done)))
                                     : lp_in_ack[3];

endmodule

`default_nettype wire
