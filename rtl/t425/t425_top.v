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
    input  wire        clk_i,
    input  wire        rst_i,   // synchronous, active-high (see header note)

    // memory image load (sim harness / boot aid; superseded by link boot)
    input  wire        load_en_i,
    input  wire [9:0]  load_widx_i,
    input  wire [31:0] load_data_i,

    // instruction-commit trace
    output wire        trace_valid_o,
    output wire [31:0] trace_pc_o,
    output wire [3:0]  trace_fn_o,
    output wire [31:0] trace_op_o,
    output wire [31:0] trace_a_o,
    output wire [31:0] trace_b_o,
    output wire [31:0] trace_c_o,
    output wire [31:0] trace_wptr_o,

    // write channel
    output wire        wr_valid_o,
    output wire [31:0] wr_addr_o,
    output wire [31:0] wr_data_o,
    output wire [3:0]  wr_be_o,          // 4'hF = word; else one byte lane

    output wire        error_o,
    output wire        halted_o           // scheduler idle (no runnable process)
);

    wire [31:0] ram_raddr, ram_rdata, ram_waddr, ram_wdata;
    wire        ram_wr;
    wire [3:0]  ram_wbe;

    t425_core #(
        .ENTRY_IPTR (ENTRY_IPTR),
        .ENTRY_WPTR (ENTRY_WPTR)
    ) core (
        .clk_i      (clk_i),
        .rst_i      (rst_i),
        .ram_raddr_o(ram_raddr),
        .ram_rdata_i(ram_rdata),
        .ram_wr_o   (ram_wr),
        .ram_waddr_o(ram_waddr),
        .ram_wbe_o  (ram_wbe),
        .ram_wdata_o(ram_wdata),
        .trace_valid_o(trace_valid_o),
        .trace_pc_o (trace_pc_o),
        .trace_fn_o (trace_fn_o),
        .trace_op_o (trace_op_o),
        .trace_a_o  (trace_a_o),
        .trace_b_o  (trace_b_o),
        .trace_c_o  (trace_c_o),
        .trace_wptr_o(trace_wptr_o),
        .wr_valid_o (wr_valid_o),
        .wr_addr_o  (wr_addr_o),
        .wr_data_o  (wr_data_o),
        .wr_be_o    (wr_be_o),
        .error_o    (error_o),
        .halted_o   (halted_o)
    );

    t425_ram ram (
        .clk_i      (clk_i),
        .load_en_i  (load_en_i),
        .load_widx_i(load_widx_i),
        .load_data_i(load_data_i),
        .raddr_i    (ram_raddr),
        .rdata_o    (ram_rdata),
        .wr_en_i    (ram_wr),
        .waddr_i    (ram_waddr),
        .wbe_i      (ram_wbe),
        .wdata_i    (ram_wdata)
    );

endmodule

`default_nettype wire
