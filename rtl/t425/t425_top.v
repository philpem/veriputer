// t425_top - Phase 2a top level: core + on-chip RAM + trace/write channels.
//
// The commit-trace and write-channel ports are the harness contract shared
// with the Phase 1 stub (see PLAN.md). External memory interface lands in
// Phase 2c; link engines in Phase 4.

`default_nettype none

module t425_top #(
    parameter ENTRY_IPTR = 32'h8000_0000,
    parameter ENTRY_WPTR = 32'h8000_1000
)(
    input  wire        clk,
    input  wire        reset,

    // memory image load (sim harness / boot aid; superseded by link boot)
    input  wire        load_en,
    input  wire [9:0]  load_widx,
    input  wire [31:0] load_data,

    // instruction-commit trace
    output wire        trace_valid,
    output wire [31:0] trace_pc,
    output wire [3:0]  trace_fn,
    output wire [31:0] trace_op,
    output wire [31:0] trace_a,
    output wire [31:0] trace_b,
    output wire [31:0] trace_c,
    output wire [31:0] trace_wptr,

    // write channel
    output wire        wr_valid,
    output wire [31:0] wr_addr,
    output wire [31:0] wr_data,
    output wire [3:0]  wr_be,          // 4'hF = word; else one byte lane

    output wire        error
);

    wire [31:0] ram_raddr, ram_rdata, ram_waddr, ram_wdata;
    wire        ram_wr;
    wire [3:0]  ram_wbe;

    t425_core #(
        .ENTRY_IPTR (ENTRY_IPTR),
        .ENTRY_WPTR (ENTRY_WPTR)
    ) core (
        .clk        (clk),
        .reset      (reset),
        .ram_raddr  (ram_raddr),
        .ram_rdata  (ram_rdata),
        .ram_wr     (ram_wr),
        .ram_waddr  (ram_waddr),
        .ram_wbe    (ram_wbe),
        .ram_wdata  (ram_wdata),
        .trace_valid(trace_valid),
        .trace_pc   (trace_pc),
        .trace_fn   (trace_fn),
        .trace_op   (trace_op),
        .trace_a    (trace_a),
        .trace_b    (trace_b),
        .trace_c    (trace_c),
        .trace_wptr (trace_wptr),
        .wr_valid   (wr_valid),
        .wr_addr    (wr_addr),
        .wr_data    (wr_data),
        .wr_be      (wr_be),
        .error      (error)
    );

    t425_ram ram (
        .clk       (clk),
        .load_en   (load_en),
        .load_widx (load_widx),
        .load_data (load_data),
        .raddr     (ram_raddr),
        .rdata     (ram_rdata),
        .wr_en     (ram_wr),
        .waddr     (ram_waddr),
        .wbe       (ram_wbe),
        .wdata     (ram_wdata)
    );

endmodule

`default_nettype wire
