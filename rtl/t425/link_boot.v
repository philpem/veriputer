// link_boot - T425 boot-from-link receiver (Phase 4d).
//
// The T425's boot-from-link receiver lives in the LINK ENGINE, not in CPU
// microcode: the transputer is ready to receive the first bootstrap byte on
// any link within two processor cycles of Reset going low (t425.pdf section
// 3.5), which is far too early for any CPU instruction. This module is the
// engine-side receiver; it is instantiated inside link_engine so the parallel
// link port contract stays in one place.
//
// Protocol (t425.pdf section 3.5 "Bootstrap" and 3.6 "Peek and poke"):
//   * The first byte on the chosen link is the control byte.
//   * control > 1 : the number N of bytes to load; the next N bytes are
//       written to internal memory starting at MemStart (0x80000070). The
//       transputer then starts executing at MemStart as a LOW priority
//       process with A = B = 0 and C = the bootstrapping link's input-channel
//       word (FINDINGS F12); workspace immediately above the loaded code.
//   * control == 0: poke - four little-endian address bytes then four
//       little-endian data bytes; the word is written, then the receiver
//       returns to waiting.
//   * control == 1: peek - four little-endian address bytes; the word at
//       that address is sent back, little-endian, on the OUTPUT lane of the
//       SAME link, then the receiver returns to waiting.
//   Address and data travel on the same link as the control byte, and any
//   number of pokes/peeks may precede the count-load.
//
// The receiver drives its own link handshakes and a RAM master port. It only
// runs while boot_en_i is high and the count-load has not completed; once
// boot_done_o rises it releases the lanes and RAM port to the hard-channel
// engine (link_engine muxes on boot_active). boot_wptr_o is the workspace
// pointer the CPU adopts, MemStart + N rounded up to a word boundary.

`default_nettype none

module link_boot #(
    parameter [31:0] MEM_START = 32'h80000070
)(
    input  wire        clk_i,
    input  wire        rst_i,        // synchronous, active-high

    input  wire        boot_en_i,    // link-boot mode selected
    // start (0x1FF) soft reset: re-arm the receiver (clear boot_done_o and
    // return to BsIdle) so a fresh bootstrap can load after the core resets.
    input  wire        boot_rearm_i,
    output reg         boot_done_o,  // count-load completed (sticky)
    output reg  [31:0] boot_wptr_o,  // workspace base for the boot process
    output wire [31:0] boot_iptr_o,  // load/entry base (single source, F17)
    output wire [1:0]  boot_link_o,  // bootstrapping link (latched at byte 0)

    // RX lanes (one group per link): data + valid in, ack out
    input  wire [7:0]  in_d0_i,
    input  wire        in_valid0_i,
    output wire        in_ack0_o,
    input  wire [7:0]  in_d1_i,
    input  wire        in_valid1_i,
    output wire        in_ack1_o,
    input  wire [7:0]  in_d2_i,
    input  wire        in_valid2_i,
    output wire        in_ack2_o,
    input  wire [7:0]  in_d3_i,
    input  wire        in_valid3_i,
    output wire        in_ack3_o,

    // TX lanes (peek replies): data + valid out, ack in
    output wire [7:0]  out_d0_o,
    output wire        out_valid0_o,
    input  wire        out_ack0_i,
    output wire [7:0]  out_d1_o,
    output wire        out_valid1_o,
    input  wire        out_ack1_i,
    output wire [7:0]  out_d2_o,
    output wire        out_valid2_o,
    input  wire        out_ack2_i,
    output wire [7:0]  out_d3_o,
    output wire        out_valid3_o,
    input  wire        out_ack3_i,

    // memif master port (engine-side; writes are invisible to the CPU trace).
    // link_engine muxes this onto the shared bus master and answers low-page
    // (#00..#6F) accesses locally so they never reach the bus.
    output wire        mem_req_o,
    output wire [31:0] mem_addr_o,
    output wire        mem_wr_o,
    output wire [3:0]  mem_wbe_o,
    output wire [31:0] mem_wdata_o,
    input  wire        mem_ready_i,
    input  wire [31:0] mem_rdata_i,

    // per-link retained inbound bytes (t425.pdf 3.5): while committed to one
    // bootstrap link, a byte arriving on another link is latched here with NO
    // ack, and stays until the normal in-channel path consumes it. ret_d_o
    // packs the four bytes as {link3,link2,link1,link0}; ret_ack_i pulses
    // from the link that consumed the retained byte.
    output wire [3:0]  ret_valid_o,
    output wire [31:0] ret_d_o,
    input  wire [3:0]  ret_ack_i,

    // per-link link_port RX buffer occupancy (that link_port's i_rdy). A link
    // whose port already holds a byte - a fresh wire byte latched before the
    // re-arm, or a retained loser byte - must not be read again as a bootstrap
    // control byte: the byte is already owned by the normal in-channel path.
    input  wire [3:0]  port_rx_busy_i
);

    // receiver states
    localparam [2:0] BsIdle   = 3'd0,  // wait for a control byte on any link
                     BsLoad   = 3'd1,  // count-load: write bytes to MemStart
                     BsAddr   = 3'd2,  // collect four address bytes
                     BsData   = 3'd3,  // poke: collect four data bytes
                     BsPoke   = 3'd4,  // poke: write the word
                     BsPeek   = 3'd5,  // peek: latch the read word
                     BsSend   = 3'd6;  // peek: send four reply bytes

    integer    k;

    // flat RX ports into an array
    wire [7:0] in_d    [0:3];
    wire       in_valid[0:3];
    wire [3:0] out_ack;

    assign in_d[0]     = in_d0_i;     assign in_d[1]     = in_d1_i;
    assign in_d[2]     = in_d2_i;     assign in_d[3]     = in_d3_i;
    assign in_valid[0] = in_valid0_i; assign in_valid[1] = in_valid1_i;
    assign in_valid[2] = in_valid2_i; assign in_valid[3] = in_valid3_i;
    assign out_ack[0]  = out_ack0_i;  assign out_ack[1]  = out_ack1_i;
    assign out_ack[2]  = out_ack2_i;  assign out_ack[3]  = out_ack3_i;

    reg  [2:0] state;
    reg  [1:0] cur_link;   // bootstrapping link, latched at the first byte
    reg        committed_r; // a control byte has chosen the bootstrap link
    reg  [7:0] count_r;    // count-load: bytes still to receive
    reg  [31:0] mem_addr;  // load cursor / poke & peek address
    reg  [7:0] byte_idx;   // 0..3 within a four-byte word
    reg  [31:0] word_r;    // collected poke data word
    reg  [31:0] peek_r;    // latched peek result
    reg  [7:0] send_idx;   // 0..3 peek reply byte
    reg  [7:0] snd_i;      // reply byte index including the in-cycle ack advance
    reg        peek_pending_r;  // current transaction is a peek (control == 1)

    // retained inbound bytes on links that did not win the bootstrap
    reg [7:0] ret_d0, ret_d1, ret_d2, ret_d3;
    reg [3:0] ret_valid;

    assign ret_valid_o = ret_valid;
    assign ret_d_o     = {ret_d3, ret_d2, ret_d1, ret_d0};

    // The bootstrapping link, latched when the first control byte commits.
    // The core uses it to set C to the boot link's input-channel word
    // (FINDINGS F12: C = 0x80000010 + 4*link, the pahihu t4 convention).
    assign boot_link_o = cur_link;

    // Export the load base so the core's fetch base is driven from the same
    // parameter, not an independent top-level input (M4 / FINDINGS F17).
    assign boot_iptr_o = MEM_START;

    // one latch term per link: a non-winning inbound byte is captured with no
    // ack while boot is committed; the simultaneous-loser case is caught in
    // the commit cycle itself (sel_link), the rest once committed_r is set.
    // A link whose link_port already holds a byte (port_rx_busy_i) is skipped:
    // the byte is already owned by the normal in-channel path and must not be
    // re-latched here (that would hand it to link_port twice).
    wire latch0 = !boot_done_o && !ret_valid[0] && !port_rx_busy_i[0] && in_valid[0] &&
                  ((committed_r && (cur_link != 2'd0)) ||
                   (!committed_r && sel_valid && (sel_link != 2'd0)));
    wire latch1 = !boot_done_o && !ret_valid[1] && !port_rx_busy_i[1] && in_valid[1] &&
                  ((committed_r && (cur_link != 2'd1)) ||
                   (!committed_r && sel_valid && (sel_link != 2'd1)));
    wire latch2 = !boot_done_o && !ret_valid[2] && !port_rx_busy_i[2] && in_valid[2] &&
                  ((committed_r && (cur_link != 2'd2)) ||
                   (!committed_r && sel_valid && (sel_link != 2'd2)));
    wire latch3 = !boot_done_o && !ret_valid[3] && !port_rx_busy_i[3] && in_valid[3] &&
                  ((committed_r && (cur_link != 2'd3)) ||
                   (!committed_r && sel_valid && (sel_link != 2'd3)));

    // lowest-index link presenting a byte (any link can bootstrap). A link
    // that already holds a byte in its link_port (port_rx_busy_i) or as a
    // retained loser byte (ret_valid) is excluded: it cannot be a fresh
    // bootstrap control byte, and selecting it would re-boot the node.
    wire [3:0] sel_busy = port_rx_busy_i | ret_valid;
    reg        sel_valid;
    reg  [1:0] sel_link;
    always @* begin
        sel_valid = 1'b0;
        sel_link  = 2'd0;
        for (k = 3; k >= 0; k = k - 1)
            if (in_valid[k] && !sel_busy[k]) begin
                sel_valid = 1'b1;
                sel_link  = k[1:0];
            end
    end

    // ------------------------------------------------------------------
    // combinational handshakes + memif request, keyed on the current state.
    // The RX ack is asserted in the cycle the byte is consumed: for a load
    // byte that is the cycle the RAM write completes (mem_ready_i). The
    // request is held stable until ready (single-outstanding memif), so the
    // inbound byte is likewise held on the lane until it is acked.
    reg [3:0] in_ack;
    reg [3:0] out_valid;
    reg [7:0] out_d [0:3];
    reg        mreq, mwr;
    reg [31:0] maddr, mwdata;
    reg [3:0]  mwbe;
    always @* begin
        in_ack    = 4'h0;
        out_valid = 4'h0;
        out_d[0]  = 8'h0; out_d[1] = 8'h0;
        out_d[2]  = 8'h0; out_d[3] = 8'h0;
        mreq      = 1'b0;
        mwr       = 1'b0;
        maddr     = 32'h0;
        mwbe      = 4'h0;
        mwdata    = 32'h0;
        case (state)
            BsIdle: begin
                if (boot_en_i && !boot_done_o) begin
                    if (!committed_r && sel_valid)
                        in_ack[sel_link] = 1'b1;
                    else if (committed_r && in_valid[cur_link])
                        in_ack[cur_link] = 1'b1;
                end
            end
            BsLoad: begin
                if (in_valid[cur_link]) begin
                    mreq   = 1'b1;
                    mwr    = 1'b1;
                    maddr  = mem_addr;
                    mwbe   = 4'h1 << mem_addr[1:0];
                    mwdata = {24'h0, in_d[cur_link]} << (8 * mem_addr[1:0]);
                    if (mem_ready_i) in_ack[cur_link] = 1'b1;
                end
            end
            BsAddr, BsData: begin
                if (in_valid[cur_link])
                    in_ack[cur_link] = 1'b1;
            end
            BsPoke: begin
                mreq   = 1'b1;
                mwr    = 1'b1;
                maddr  = mem_addr;
                mwbe   = 4'hF;
                mwdata = word_r;
            end
            BsPeek: begin
                mreq   = 1'b1;
                mwr    = 1'b0;
                maddr  = mem_addr;
            end
            BsSend: begin
                // A serializer samples the next byte on the same edge it
                // consumes the previous byte's ack, so the reply data must
                // advance combinationally within the ack cycle (a registered
                // send_idx would re-present the stale byte and duplicate it
                // on the wire). This mirrors the hard-channel lane's next-byte
                // presentation without a valid gap.
                out_valid[cur_link] = 1'b1;
                out_d[cur_link]     = peek_r[8 * snd_i +: 8];
            end
            default: ;
        endcase
    end

    assign mem_req_o   = mreq;
    assign mem_addr_o  = maddr;
    assign mem_wr_o    = mwr;
    assign mem_wbe_o   = mwbe;
    assign mem_wdata_o = mwdata;

    // Peek reply byte index, advanced within the acknowledge cycle (see the
    // BsSend comment). Kept out of the main handshake block so the serializer's
    // in-cycle sample of out_d sees the next byte.
    always @* begin
        if (out_ack[cur_link] && (send_idx != 8'd3))
            snd_i = send_idx + 8'd1;
        else
            snd_i = send_idx;
    end

    assign in_ack0_o = in_ack[0]; assign in_ack1_o = in_ack[1];
    assign in_ack2_o = in_ack[2]; assign in_ack3_o = in_ack[3];

    assign out_valid0_o = out_valid[0]; assign out_d0_o = out_d[0];
    assign out_valid1_o = out_valid[1]; assign out_d1_o = out_d[1];
    assign out_valid2_o = out_valid[2]; assign out_d2_o = out_d[2];
    assign out_valid3_o = out_valid[3]; assign out_d3_o = out_d[3];

    // ------------------------------------------------------------------
    always @(posedge clk_i) begin
        if (rst_i || boot_rearm_i) begin
            state       <= BsIdle;
            boot_done_o <= 1'b0;
            boot_wptr_o <= 32'h0;
            cur_link    <= 2'd0;
            committed_r <= 1'b0;
            count_r     <= 8'h0;
            mem_addr    <= MEM_START;
            byte_idx    <= 8'h0;
            word_r      <= 32'h0;
            peek_r      <= 32'h0;
            send_idx    <= 8'h0;
        end else if (!boot_en_i) begin
            // link-boot disabled: stay parked, release the lanes/port
            state       <= BsIdle;
            boot_done_o <= 1'b0;
            committed_r <= 1'b0;
        end else begin
            case (state)
                BsIdle: begin
                    if (!boot_done_o) begin
                        if (!committed_r) begin
                            // wait for the first bootstrap message on any
                            // link: first-arrival wins and commits the core
                            if (sel_valid) begin
                                cur_link    <= sel_link;
                                committed_r <= 1'b1;
                                mem_addr    <= MEM_START;
                                byte_idx    <= 8'h0;
                                if (in_d[sel_link] > 8'd1) begin
                                    count_r <= in_d[sel_link];
                                    state   <= BsLoad;
                                end else begin
                                    mem_addr <= 32'h0;
                                    word_r   <= 32'h0;
                                    state    <= BsAddr;
                                end
                            end
                        end else if (in_valid[cur_link]) begin
                            // committed: later control bytes arrive on the
                            // bootstrapping link only
                            mem_addr <= MEM_START;
                            byte_idx <= 8'h0;
                            if (in_d[cur_link] > 8'd1) begin
                                count_r <= in_d[cur_link];
                                state   <= BsLoad;
                            end else begin
                                mem_addr <= 32'h0;
                                word_r   <= 32'h0;
                                state    <= BsAddr;
                            end
                        end
                    end
                end
                BsLoad: begin
                    if (in_valid[cur_link] && mem_ready_i) begin
                        mem_addr <= mem_addr + 32'd1;
                        if (count_r == 8'd1) begin
                            // last byte: workspace = first free word above
                            count_r     <= 8'h0;
                            boot_wptr_o <= (mem_addr + 32'd4) & 32'hFFFFFFFC;
                            boot_done_o <= 1'b1;
                            state       <= BsIdle;
                        end else begin
                            count_r <= count_r - 8'd1;
                        end
                    end
                end
                BsAddr: begin
                    if (in_valid[cur_link]) begin
                        mem_addr <= (mem_addr & ~(32'hFF << (8 * byte_idx)))
                                    | ({24'h0, in_d[cur_link]} << (8 * byte_idx));
                        if (byte_idx == 8'd3) begin
                            byte_idx <= 8'h0;
                            word_r   <= 32'h0;
                            // control 0 = poke (collect data), 1 = peek
                            state    <= peek_pending_r ? BsPeek : BsData;
                        end else begin
                            byte_idx <= byte_idx + 8'd1;
                        end
                    end
                end
                BsData: begin
                    if (in_valid[cur_link]) begin
                        word_r <= (word_r & ~(32'hFF << (8 * byte_idx)))
                                  | ({24'h0, in_d[cur_link]} << (8 * byte_idx));
                        if (byte_idx == 8'd3) begin
                            state <= BsPoke;
                        end else begin
                            byte_idx <= byte_idx + 8'd1;
                        end
                    end
                end
                BsPoke: begin
                    if (mem_ready_i) state <= BsIdle;
                end
                BsPeek: begin
                    if (mem_ready_i) begin
                        peek_r   <= mem_rdata_i;   // memif read (addr = mem_addr)
                        send_idx <= 8'h0;
                        state    <= BsSend;
                    end
                end
                BsSend: begin
                    if (out_ack[cur_link]) begin
                        if (send_idx == 8'd3)
                            state <= BsIdle;
                        else
                            send_idx <= send_idx + 8'd1;
                    end
                end
                default: state <= BsIdle;
            endcase
        end
    end

    // registered flag: the current transaction is a peek when control == 1
    always @(posedge clk_i) begin
        if (rst_i || boot_rearm_i || !boot_en_i)
            peek_pending_r <= 1'b0;
        else if (state == BsIdle && !boot_done_o) begin
            if (!committed_r && sel_valid)
                peek_pending_r <= (in_d[sel_link] == 8'd1);
            else if (committed_r && in_valid[cur_link])
                peek_pending_r <= (in_d[cur_link] == 8'd1);
        end
    end

    // ------------------------------------------------------------------
    // Retained inbound bytes (t425.pdf 3.5): after the core commits to a
    // bootstrap link, a byte that arrives on any other link is latched with
    // NO acknowledge. It is held until the normal in-channel path consumes
    // it (ret_ack_i). The simultaneous-loser case is caught in the same
    // cycle the winning byte commits. Bytes are only pulled from the wire,
    // never from the other links' handshakes, so the loser's lane is left
    // alone while boot is in progress.
    always @(posedge clk_i) begin
        if (rst_i || boot_rearm_i || !boot_en_i) begin
            ret_valid <= 4'h0;
        end else begin
            if (ret_ack_i[0])  ret_valid[0] <= 1'b0;
            else if (latch0)   ret_valid[0] <= 1'b1;
            if (ret_ack_i[1])  ret_valid[1] <= 1'b0;
            else if (latch1)   ret_valid[1] <= 1'b1;
            if (ret_ack_i[2])  ret_valid[2] <= 1'b0;
            else if (latch2)   ret_valid[2] <= 1'b1;
            if (ret_ack_i[3])  ret_valid[3] <= 1'b0;
            else if (latch3)   ret_valid[3] <= 1'b1;
            if (latch0) ret_d0 <= in_d[0];
            if (latch1) ret_d1 <= in_d[1];
            if (latch2) ret_d2 <= in_d[2];
            if (latch3) ret_d3 <= in_d[3];
        end
    end

endmodule

`default_nettype wire
