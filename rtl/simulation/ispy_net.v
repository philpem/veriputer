// ispy_net - parameterised T425 network for the ispy topology regression.
//
// A single wrapper that instantiates 1..3 unmodified t425_top cores on one
// clock/reset and cross-wires their link lanes per a selectable TOPOLOGY. Node
// 0's Link0 parallel byte lane is always brought out to the harness (which
// exposes it over the AF_UNIX socket ispy speaks); every network link is a
// direct port-to-port cross-connect by default, as in soc2.v / ispy2.v.
// link_delay_i enables source-owned byte pacing for timing experiments only.
//
//   TOPOLOGY  NODES  cross-connects (host is node0.Link0)
//   --------  -----  ------------------------------------------------
//   single      1    none
//   line        2    n0.L1 <-> n1.L1
//   ring        2    n0.L1 <-> n1.L2, n0.L2 <-> n1.L1
//   ring3       3    n0.L1 <-> n1.L2, n1.L1 <-> n2.L2, n2.L1 <-> n0.L2
//   all         2    n0.L1 <-> n1.L3, n0.L2 <-> n1.L2, n0.L3 <-> n1.L1
//
// Node 0 is loaded/booted from the host; nodes 1 and 2 are link-booted
// (boot_en_i driven high, no RAM image) - the standard transputer network
// bring-up where node 0 distributes its neighbours' bootstraps.
//
// Parameters are integers (Verilog-2001 subset; no string parameters). The
// named codes below are what scripts/run_sim.py passes as -GTOPOLOGY/-GNODES.
// Per-core trace / write / engine-RAM observation / error ports mirror
// ispy2.v so the same harness contract applies; nodes beyond NODES have their
// observation outputs tied to zero (the harness compiles one port set).
//
// Link lanes are held in small unpacked arrays indexed [node][link-1] (links
// 1..3; link 0 is the host lane on node 0 and idle elsewhere). A single
// combinational block selects the cross-connects by TOPOLOGY, so every array
// element has exactly one driver.

`default_nettype none

module ispy_net #(
    // Shared identity for every node; independent of instruction features.
    parameter [31:0] DEVICE_ID = DEVICE_ID_T425_A,
    parameter integer INCLUDE_T800_OPS = 0,
    parameter integer INCLUDE_T805_FPU = 0,
    // 0=single 1=line 2=ring 3=ring3 4=all (see header)
    parameter integer TOPOLOGY = 1,
    parameter integer NODES    = 2,
    parameter integer SELF_TICK = 1,
    // Serial algorithms preserve the documented counted execution timing.
    parameter integer SHIFT_ALGORITHM = SHIFTER_SERIAL,
    parameter integer NORM_ALGORITHM = NORMALIZER_SERIAL,
    parameter integer BITCNT_ALGORITHM = BITCOUNTER_SERIAL,
    parameter integer MOVE2D_ALGORITHM = MOVE2D_T425,
    parameter integer CRC_ALGORITHM = CRC_SERIAL,
    parameter integer MUL_ALGORITHM = MULTIPLIER_SHIFT_ADD,
    parameter integer DIV_ALGORITHM = DIVIDER_NONRESTORING,
    parameter integer ACCURATE_INSTRUCTION_TIMING = 0
)(
    input  wire        clk_i,
    input  wire        rst_i,   // synchronous, active-high

    // Opt-in simulation timing experiments; zero delay preserves direct lanes.
    input  wire [31:0] link_delay_i,
    input  wire        tick_i,
    output wire        self_tick_o,
    output wire [8:0]  link_transfer_o,
    output wire [71:0] link_data_o,

    // -------- node0 host link (its Link0) --------
    input  wire [7:0]  host_in_d_i,
    input  wire        host_in_valid_i,
    output wire        host_in_ack_o,
    output wire [7:0]  host_out_d_o,
    output wire        host_out_valid_o,
    input  wire        host_out_ack_i,

    // -------- node 0 --------
    input  wire [31:0] boot0_iptr_i,
    input  wire        boot0_en_i,
    input  wire        load0_en_i,
    input  wire [9:0]  load0_widx_i,
    input  wire [31:0] load0_data_i,
    input  wire        analyse0_i,

    output wire        trace0_valid_o,
    output wire [31:0] trace0_pc_o,
    output wire [3:0]  trace0_fn_o,
    output wire [31:0] trace0_op_o,
    output wire [31:0] trace0_a_o,
    output wire [31:0] trace0_b_o,
    output wire [31:0] trace0_c_o,
    output wire [31:0] trace0_wptr_o,

    output wire        wr0_valid_o,
    output wire        wr0_copy_word_o,
    output wire [31:0] wr0_addr_o,
    output wire [31:0] wr0_data_o,
    output wire [3:0]  wr0_be_o,

    output wire        e0_we_o,
    output wire [31:0] e0_waddr_o,
    output wire [3:0]  e0_wbe_o,
    output wire [31:0] e0_wdata_o,

    output wire        error0_o,
    output wire        errorpin0_o,
    output wire        halted0_o,

    // node 1 / node 2 load+boot inputs are consumed only when NODES selects
    // those cores; silence the expected unused-signal warning for the
    // topologies that instantiate fewer nodes.
    /* verilator lint_off UNUSEDSIGNAL */
    // -------- node 1 --------
    input  wire [31:0] boot1_iptr_i,
    input  wire        boot1_en_i,
    input  wire        load1_en_i,
    input  wire [9:0]  load1_widx_i,
    input  wire [31:0] load1_data_i,

    output wire        trace1_valid_o,
    output wire [31:0] trace1_pc_o,
    output wire [3:0]  trace1_fn_o,
    output wire [31:0] trace1_op_o,
    output wire [31:0] trace1_a_o,
    output wire [31:0] trace1_b_o,
    output wire [31:0] trace1_c_o,
    output wire [31:0] trace1_wptr_o,

    output wire        wr1_valid_o,
    output wire        wr1_copy_word_o,
    output wire [31:0] wr1_addr_o,
    output wire [31:0] wr1_data_o,
    output wire [3:0]  wr1_be_o,

    output wire        e1_we_o,
    output wire [31:0] e1_waddr_o,
    output wire [3:0]  e1_wbe_o,
    output wire [31:0] e1_wdata_o,

    output wire        error1_o,
    output wire        errorpin1_o,
    output wire        halted1_o,

    // -------- node 2 --------
    input  wire [31:0] boot2_iptr_i,
    input  wire        boot2_en_i,
    input  wire        load2_en_i,
    input  wire [9:0]  load2_widx_i,
    input  wire [31:0] load2_data_i,
    /* verilator lint_on UNUSEDSIGNAL */

    output wire        trace2_valid_o,
    output wire [31:0] trace2_pc_o,
    output wire [3:0]  trace2_fn_o,
    output wire [31:0] trace2_op_o,
    output wire [31:0] trace2_a_o,
    output wire [31:0] trace2_b_o,
    output wire [31:0] trace2_c_o,
    output wire [31:0] trace2_wptr_o,

    output wire        wr2_valid_o,
    output wire        wr2_copy_word_o,
    output wire [31:0] wr2_addr_o,
    output wire [31:0] wr2_data_o,
    output wire [3:0]  wr2_be_o,

    output wire        e2_we_o,
    output wire [31:0] e2_waddr_o,
    output wire [3:0]  e2_wbe_o,
    output wire [31:0] e2_wdata_o,

    output wire        error2_o,
    output wire        errorpin2_o,
    output wire        halted2_o
);

    `include "t425_algorithms.vh"
    `include "t425_device_ids.vh"

    assign self_tick_o = (SELF_TICK != 0);

    localparam integer TOPO_SINGLE = 0;
    localparam integer TOPO_LINE   = 1;
    localparam integer TOPO_RING   = 2;
    localparam integer TOPO_RING3  = 3;
    localparam integer TOPO_ALL    = 4;

    // Link-lane nets: [node][link-1]. l_out_d/l_out_v/l_in_ack come from the
    // core instances; l_in_d/l_in_v/l_out_ack are driven by the crossbar.
    /* verilator lint_off UNOPTFLAT */
    wire [7:0] l_out_d   [0:2][0:2];
    wire       l_out_v   [0:2][0:2];
    wire       l_in_ack  [0:2][0:2];
    reg  [7:0] l_in_d    [0:2][0:2];
    reg        l_in_v    [0:2][0:2];
    reg        l_out_ack [0:2][0:2];
    /* verilator lint_on UNOPTFLAT */

    wire l_ready [0:2][0:2];
    wire [7:0] host_raw_d;
    wire host_raw_v, host_raw_ack, host_in_ready, host_out_ready;
    assign host_out_d_o = host_raw_d;
    assign host_out_valid_o = host_raw_v && host_out_ready;
    assign host_in_ack_o = host_raw_ack && host_in_ready;
    ispy_lane_delay host_rx_delay (
        .clk_i(clk_i), .rst_i(rst_i), .delay_i(link_delay_i),
        .valid_i(host_in_valid_i), .ack_i(host_in_ack_o), .ready_o(host_in_ready)
    );
    ispy_lane_delay host_tx_delay (
        .clk_i(clk_i), .rst_i(rst_i), .delay_i(link_delay_i),
        .valid_i(host_raw_v), .ack_i(host_out_ack_i && host_out_ready),
        .ready_o(host_out_ready)
    );
    genvar pn, pk;
    generate
        for (pn = 0; pn < 3; pn = pn + 1) begin : g_pace_node
            for (pk = 0; pk < 3; pk = pk + 1) begin : g_pace_link
                ispy_lane_delay lane_delay (
                    .clk_i(clk_i), .rst_i(rst_i), .delay_i(link_delay_i),
                    .valid_i(l_out_v[pn][pk]), .ack_i(l_out_ack[pn][pk]),
                    .ready_o(l_ready[pn][pk])
                );
                assign link_transfer_o[pn*3+pk] = l_out_v[pn][pk] && l_out_ack[pn][pk];
                assign link_data_o[(pn*3+pk)*8 +: 8] = l_out_d[pn][pk];
            end
        end
    endgenerate

    integer n, k;

    // ---- crossbar: idle everything, then wire the selected topology ------
    // Each macro argument (a,la)-(b,lb) is a bidirectional link pair; la/lb
    // are 0..2 meaning Link1..Link3.
`define ISPYSWAP(a, la, b, lb) \
        l_in_d[a][la]    = l_out_d[b][lb];  \
        l_in_v[a][la]    = l_out_v[b][lb] && l_ready[b][lb];  \
        l_out_ack[a][la] = l_in_ack[b][lb] && l_ready[a][la]; \
        l_in_d[b][lb]    = l_out_d[a][la];  \
        l_in_v[b][lb]    = l_out_v[a][la] && l_ready[a][la];  \
        l_out_ack[b][lb] = l_in_ack[a][la] && l_ready[b][lb]
    always @* begin
        for (n = 0; n < 3; n = n + 1) begin
            for (k = 0; k < 3; k = k + 1) begin
                l_in_d[n][k]    = 8'h00;
                l_in_v[n][k]    = 1'b0;
                l_out_ack[n][k] = 1'b0;
            end
        end
        case (TOPOLOGY)
            TOPO_SINGLE: ;                        // no network links
            TOPO_LINE: begin
                `ISPYSWAP(0, 0, 1, 0);            // n0.L1 <-> n1.L1
            end
            TOPO_RING: begin
                `ISPYSWAP(0, 0, 1, 1);            // n0.L1 <-> n1.L2
                `ISPYSWAP(0, 1, 1, 0);            // n0.L2 <-> n1.L1
            end
            TOPO_RING3: begin
                `ISPYSWAP(0, 0, 1, 1);            // n0.L1 <-> n1.L2
                `ISPYSWAP(1, 0, 2, 1);            // n1.L1 <-> n2.L2
                `ISPYSWAP(2, 0, 0, 1);            // n2.L1 <-> n0.L2
            end
            TOPO_ALL: begin
                `ISPYSWAP(0, 0, 1, 2);            // n0.L1 <-> n1.L3
                `ISPYSWAP(0, 1, 1, 1);            // n0.L2 <-> n1.L2
                `ISPYSWAP(0, 2, 1, 0);            // n0.L3 <-> n1.L1
            end
            default: ;                            // single: no network links
        endcase
    end
`undef ISPYSWAP

    // ---- tie off link nets of nodes that are not instantiated -----------
    genvar gn, gk;
    generate
        for (gn = 0; gn < 3; gn = gn + 1) begin : g_off
            if (gn >= NODES) begin : g_unused
                for (gk = 0; gk < 3; gk = gk + 1) begin : g_lane
                    assign l_out_d[gn][gk]  = 8'h00;
                    assign l_out_v[gn][gk]  = 1'b0;
                    assign l_in_ack[gn][gk] = 1'b0;
                end
            end
        end
    endgenerate

    // The core instances' unused link lanes and boot_done outputs are left
    // open on purpose (documented topology), so silence PINCONNECTEMPTY.
    /* verilator lint_off PINCONNECTEMPTY */

    // ---------------------------------------------------------------
    // node 0: Link0 -> host socket; Links 1..3 -> crossbar. Always present.
    // ---------------------------------------------------------------
    t425_top #(
        .DEVICE_ID(DEVICE_ID),
        .INCLUDE_T800_OPS(INCLUDE_T800_OPS),
        .INCLUDE_T805_FPU(INCLUDE_T805_FPU),
        .SELF_TICK(SELF_TICK),
        .SHIFT_ALGORITHM(SHIFT_ALGORITHM),
        .NORM_ALGORITHM(NORM_ALGORITHM),
        .BITCNT_ALGORITHM(BITCNT_ALGORITHM),
        .MOVE2D_ALGORITHM(MOVE2D_ALGORITHM),
        .CRC_ALGORITHM(CRC_ALGORITHM),
        .MUL_ALGORITHM(MUL_ALGORITHM),
        .DIV_ALGORITHM(DIV_ALGORITHM),
        .ACCURATE_INSTRUCTION_TIMING(ACCURATE_INSTRUCTION_TIMING)
    ) u_node0 (
        .memory_init_hold_i(1'b0),
        .clk_i            (clk_i),
        .rst_i            (rst_i),
        .tick_i           (tick_i),
        .tmr_step_o       (),
        .timer_hi_o       (),
        .timer_lo_o       (),
        .analyse_i        (analyse0_i),
        .errorin_i        (1'b0),
        .eventreq_i       (1'b0),
        .eventack_o       (),
        .eventwaiting_o   (),
        .boot_iptr_i      (boot0_iptr_i),
        .boot_en_i        (boot0_en_i),
        .bootfromrom_i    (1'b0),
        .ext_mem_req_o(),
        .ext_mem_addr_o(),
        .ext_mem_wr_o(),
        .ext_mem_wbe_o(),
        .ext_mem_wdata_o(),
        .ext_mem_ready_i(1'b0),
        .ext_mem_rdata_i(32'b0),
        .load_en_i        (load0_en_i),
        .load_widx_i      (load0_widx_i),
        .load_data_i      (load0_data_i),
        .trace_valid_o    (trace0_valid_o),
        .trace_pc_o       (trace0_pc_o),
        .trace_fn_o       (trace0_fn_o),
        .trace_op_o       (trace0_op_o),
        .trace_a_o        (trace0_a_o),
        .trace_b_o        (trace0_b_o),
        .trace_c_o        (trace0_c_o),
        .trace_wptr_o     (trace0_wptr_o),
        .wr_valid_o       (wr0_valid_o),
        .wr_copy_word_o(wr0_copy_word_o),
        .wr_addr_o        (wr0_addr_o),
        .wr_data_o        (wr0_data_o),
        .wr_be_o          (wr0_be_o),
        .e_we_o           (e0_we_o),
        .e_waddr_o        (e0_waddr_o),
        .e_wbe_o          (e0_wbe_o),
        .e_wdata_o        (e0_wdata_o),
        .error_o          (error0_o),
        .errorpin_o       (errorpin0_o),
        .halted_o         (halted0_o),
        .boot_done_o      (),

        .link0_out_d_o    (host_raw_d),
        .link0_out_valid_o(host_raw_v),
        .link0_out_ack_i  (host_out_ack_i && host_out_ready),
        .link0_in_d_i     (host_in_d_i),
        .link0_in_valid_i (host_in_valid_i && host_in_ready),
        .link0_in_ack_o   (host_raw_ack),

        .link1_out_d_o    (l_out_d[0][0]),
        .link1_out_valid_o(l_out_v[0][0]),
        .link1_out_ack_i  (l_out_ack[0][0]),
        .link1_in_d_i     (l_in_d[0][0]),
        .link1_in_valid_i (l_in_v[0][0]),
        .link1_in_ack_o   (l_in_ack[0][0]),

        .link2_out_d_o    (l_out_d[0][1]),
        .link2_out_valid_o(l_out_v[0][1]),
        .link2_out_ack_i  (l_out_ack[0][1]),
        .link2_in_d_i     (l_in_d[0][1]),
        .link2_in_valid_i (l_in_v[0][1]),
        .link2_in_ack_o   (l_in_ack[0][1]),

        .link3_out_d_o    (l_out_d[0][2]),
        .link3_out_valid_o(l_out_v[0][2]),
        .link3_out_ack_i  (l_out_ack[0][2]),
        .link3_in_d_i     (l_in_d[0][2]),
        .link3_in_valid_i (l_in_v[0][2]),
        .link3_in_ack_o   (l_in_ack[0][2])
    );

    // ---------------------------------------------------------------
    // node 1: link-booted; Link0 idle, Links 1..3 -> crossbar.
    // ---------------------------------------------------------------
    generate
        if (NODES > 1) begin : g_node1
            t425_top #(
        .DEVICE_ID(DEVICE_ID),
        .INCLUDE_T800_OPS(INCLUDE_T800_OPS),
        .INCLUDE_T805_FPU(INCLUDE_T805_FPU),
                .SELF_TICK(SELF_TICK),
                .SHIFT_ALGORITHM(SHIFT_ALGORITHM),
        .NORM_ALGORITHM(NORM_ALGORITHM),
        .BITCNT_ALGORITHM(BITCNT_ALGORITHM),
        .MOVE2D_ALGORITHM(MOVE2D_ALGORITHM),
                .CRC_ALGORITHM(CRC_ALGORITHM),
                .MUL_ALGORITHM(MUL_ALGORITHM),
                .DIV_ALGORITHM(DIV_ALGORITHM),
        .ACCURATE_INSTRUCTION_TIMING(ACCURATE_INSTRUCTION_TIMING)
            ) u_node1 (
                .memory_init_hold_i(1'b0),
                .clk_i            (clk_i),
                .rst_i            (rst_i),
                .tick_i           (tick_i),
                .tmr_step_o       (),
                .timer_hi_o       (),
                .timer_lo_o       (),
                .analyse_i        (1'b0),
                .errorin_i        (1'b0),
                .eventreq_i       (1'b0),
                .eventack_o       (),
                .eventwaiting_o   (),
                .boot_iptr_i      (boot1_iptr_i),
                .boot_en_i        (boot1_en_i),
                .bootfromrom_i    (1'b0),
                .ext_mem_req_o(),
                .ext_mem_addr_o(),
                .ext_mem_wr_o(),
                .ext_mem_wbe_o(),
                .ext_mem_wdata_o(),
                .ext_mem_ready_i(1'b0),
                .ext_mem_rdata_i(32'b0),
                .load_en_i        (load1_en_i),
                .load_widx_i      (load1_widx_i),
                .load_data_i      (load1_data_i),
                .trace_valid_o    (trace1_valid_o),
                .trace_pc_o       (trace1_pc_o),
                .trace_fn_o       (trace1_fn_o),
                .trace_op_o       (trace1_op_o),
                .trace_a_o        (trace1_a_o),
                .trace_b_o        (trace1_b_o),
                .trace_c_o        (trace1_c_o),
                .trace_wptr_o     (trace1_wptr_o),
                .wr_valid_o       (wr1_valid_o),
        .wr_copy_word_o(wr1_copy_word_o),
                .wr_addr_o        (wr1_addr_o),
                .wr_data_o        (wr1_data_o),
                .wr_be_o          (wr1_be_o),
                .e_we_o           (e1_we_o),
                .e_waddr_o        (e1_waddr_o),
                .e_wbe_o          (e1_wbe_o),
                .e_wdata_o        (e1_wdata_o),
                .error_o          (error1_o),
                .errorpin_o       (errorpin1_o),
                .halted_o         (halted1_o),
                .boot_done_o      (),

                .link0_out_d_o    (),
                .link0_out_valid_o(),
                .link0_out_ack_i  (1'b0),
                .link0_in_d_i     (8'h00),
                .link0_in_valid_i (1'b0),
                .link0_in_ack_o   (),

                .link1_out_d_o    (l_out_d[1][0]),
                .link1_out_valid_o(l_out_v[1][0]),
                .link1_out_ack_i  (l_out_ack[1][0]),
                .link1_in_d_i     (l_in_d[1][0]),
                .link1_in_valid_i (l_in_v[1][0]),
                .link1_in_ack_o   (l_in_ack[1][0]),

                .link2_out_d_o    (l_out_d[1][1]),
                .link2_out_valid_o(l_out_v[1][1]),
                .link2_out_ack_i  (l_out_ack[1][1]),
                .link2_in_d_i     (l_in_d[1][1]),
                .link2_in_valid_i (l_in_v[1][1]),
                .link2_in_ack_o   (l_in_ack[1][1]),

                .link3_out_d_o    (l_out_d[1][2]),
                .link3_out_valid_o(l_out_v[1][2]),
                .link3_out_ack_i  (l_out_ack[1][2]),
                .link3_in_d_i     (l_in_d[1][2]),
                .link3_in_valid_i (l_in_v[1][2]),
                .link3_in_ack_o   (l_in_ack[1][2])
            );
        end else begin : g_node1_off
            // observational outputs must still be driven (harness port set)
            assign trace1_valid_o = 1'b0;
            assign trace1_pc_o    = 32'h0;
            assign trace1_fn_o    = 4'h0;
            assign trace1_op_o    = 32'h0;
            assign trace1_a_o     = 32'h0;
            assign trace1_b_o     = 32'h0;
            assign trace1_c_o     = 32'h0;
            assign trace1_wptr_o  = 32'h0;
            assign wr1_valid_o    = 1'b0;
            assign wr1_copy_word_o = 1'b0;
            assign wr1_addr_o     = 32'h0;
            assign wr1_data_o     = 32'h0;
            assign wr1_be_o       = 4'h0;
            assign e1_we_o        = 1'b0;
            assign e1_waddr_o     = 32'h0;
            assign e1_wbe_o       = 4'h0;
            assign e1_wdata_o     = 32'h0;
            assign error1_o       = 1'b0;
            assign errorpin1_o    = 1'b0;
            assign halted1_o      = 1'b0;
        end
    endgenerate

    // ---------------------------------------------------------------
    // node 2: link-booted (ring3 only); Link0 idle, Links 1..3 -> crossbar.
    // ---------------------------------------------------------------
    generate
        if (NODES > 2) begin : g_node2
            t425_top #(
        .DEVICE_ID(DEVICE_ID),
        .INCLUDE_T800_OPS(INCLUDE_T800_OPS),
        .INCLUDE_T805_FPU(INCLUDE_T805_FPU),
                .SELF_TICK(SELF_TICK),
                .SHIFT_ALGORITHM(SHIFT_ALGORITHM),
        .NORM_ALGORITHM(NORM_ALGORITHM),
        .BITCNT_ALGORITHM(BITCNT_ALGORITHM),
        .MOVE2D_ALGORITHM(MOVE2D_ALGORITHM),
                .CRC_ALGORITHM(CRC_ALGORITHM),
                .MUL_ALGORITHM(MUL_ALGORITHM),
                .DIV_ALGORITHM(DIV_ALGORITHM),
        .ACCURATE_INSTRUCTION_TIMING(ACCURATE_INSTRUCTION_TIMING)
            ) u_node2 (
                .memory_init_hold_i(1'b0),
                .clk_i            (clk_i),
                .rst_i            (rst_i),
                .tick_i           (tick_i),
                .tmr_step_o       (),
                .timer_hi_o       (),
                .timer_lo_o       (),
                .analyse_i        (1'b0),
                .errorin_i        (1'b0),
                .eventreq_i       (1'b0),
                .eventack_o       (),
                .eventwaiting_o   (),
                .boot_iptr_i      (boot2_iptr_i),
                .boot_en_i        (boot2_en_i),
                .bootfromrom_i    (1'b0),
                .ext_mem_req_o(),
                .ext_mem_addr_o(),
                .ext_mem_wr_o(),
                .ext_mem_wbe_o(),
                .ext_mem_wdata_o(),
                .ext_mem_ready_i(1'b0),
                .ext_mem_rdata_i(32'b0),
                .load_en_i        (load2_en_i),
                .load_widx_i      (load2_widx_i),
                .load_data_i      (load2_data_i),
                .trace_valid_o    (trace2_valid_o),
                .trace_pc_o       (trace2_pc_o),
                .trace_fn_o       (trace2_fn_o),
                .trace_op_o       (trace2_op_o),
                .trace_a_o        (trace2_a_o),
                .trace_b_o        (trace2_b_o),
                .trace_c_o        (trace2_c_o),
                .trace_wptr_o     (trace2_wptr_o),
                .wr_valid_o       (wr2_valid_o),
        .wr_copy_word_o(wr2_copy_word_o),
                .wr_addr_o        (wr2_addr_o),
                .wr_data_o        (wr2_data_o),
                .wr_be_o          (wr2_be_o),
                .e_we_o           (e2_we_o),
                .e_waddr_o        (e2_waddr_o),
                .e_wbe_o          (e2_wbe_o),
                .e_wdata_o        (e2_wdata_o),
                .error_o          (error2_o),
                .errorpin_o       (errorpin2_o),
                .halted_o         (halted2_o),
                .boot_done_o      (),

                .link0_out_d_o    (),
                .link0_out_valid_o(),
                .link0_out_ack_i  (1'b0),
                .link0_in_d_i     (8'h00),
                .link0_in_valid_i (1'b0),
                .link0_in_ack_o   (),

                .link1_out_d_o    (l_out_d[2][0]),
                .link1_out_valid_o(l_out_v[2][0]),
                .link1_out_ack_i  (l_out_ack[2][0]),
                .link1_in_d_i     (l_in_d[2][0]),
                .link1_in_valid_i (l_in_v[2][0]),
                .link1_in_ack_o   (l_in_ack[2][0]),

                .link2_out_d_o    (l_out_d[2][1]),
                .link2_out_valid_o(l_out_v[2][1]),
                .link2_out_ack_i  (l_out_ack[2][1]),
                .link2_in_d_i     (l_in_d[2][1]),
                .link2_in_valid_i (l_in_v[2][1]),
                .link2_in_ack_o   (l_in_ack[2][1]),

                .link3_out_d_o    (l_out_d[2][2]),
                .link3_out_valid_o(l_out_v[2][2]),
                .link3_out_ack_i  (l_out_ack[2][2]),
                .link3_in_d_i     (l_in_d[2][2]),
                .link3_in_valid_i (l_in_v[2][2]),
                .link3_in_ack_o   (l_in_ack[2][2])
            );
        end else begin : g_node2_off
            assign trace2_valid_o = 1'b0;
            assign trace2_pc_o    = 32'h0;
            assign trace2_fn_o    = 4'h0;
            assign trace2_op_o    = 32'h0;
            assign trace2_a_o     = 32'h0;
            assign trace2_b_o     = 32'h0;
            assign trace2_c_o     = 32'h0;
            assign trace2_wptr_o  = 32'h0;
            assign wr2_valid_o    = 1'b0;
            assign wr2_copy_word_o = 1'b0;
            assign wr2_addr_o     = 32'h0;
            assign wr2_data_o     = 32'h0;
            assign wr2_be_o       = 4'h0;
            assign e2_we_o        = 1'b0;
            assign e2_waddr_o     = 32'h0;
            assign e2_wbe_o       = 4'h0;
            assign e2_wdata_o     = 32'h0;
            assign error2_o       = 1'b0;
            assign errorpin2_o    = 1'b0;
            assign halted2_o      = 1'b0;
        end
    endgenerate

    /* verilator lint_on PINCONNECTEMPTY */

endmodule

// Simulation wrapper adapter: no queue and no copied data. The source owns
// its byte until the receiver's ACK. Delay gates both ends of that handshake
// for N complete clocks of source-valid; reset or consumption starts a new age.
// Keep this simulation-only adapter beside its sole wrapper consumer.
/* verilator lint_off DECLFILENAME */
module ispy_lane_delay (
    input wire clk_i,
    input wire rst_i,
    input wire [31:0] delay_i,
    input wire valid_i,
    input wire ack_i,
    output wire ready_o
);
    reg [31:0] age;
    assign ready_o = (delay_i == 32'd0) || (age >= delay_i);
    always @(posedge clk_i) begin
        if (rst_i || !valid_i || ack_i) age <= 32'd0;
        else if (age < delay_i) age <= age + 32'd1;
    end
endmodule

`default_nettype wire
