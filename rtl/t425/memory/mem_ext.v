// mem_ext - external-memory backend placeholder for stage A.
//
// Any address outside the internal Fast RAM window (base 0x80000000, size
// INT_RAM_WORDS*4) decodes here instead of the old fatal ram_ok trap
// (docs/architecture.md). It completes every transfer with the same 2-cycle
// req->ready shape as mem_bram and returns 0 for reads: a well-defined
// placeholder so an out-of-range access can never hang the core.
//
// Real external memory (the authentic T-state bus, mem_t425bus) is Phase 7.
// Nothing in the stage-A corpus reaches here.

`default_nettype none

module mem_ext (
    input  wire        clk_i,
    input  wire        rst_i,  // synchronous control reset; RAM contents survive
    input  wire        mem_req_i,
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire        mem_wr_i,
    input  wire [31:0] mem_addr_i,
    input  wire [3:0]  mem_wbe_i,
    input  wire [31:0] mem_wdata_i,
    /* verilator lint_on UNUSEDSIGNAL */
    output wire        mem_ready_o,
    output wire [31:0] mem_rdata_o
);

    reg pend;
    always @(posedge clk_i) begin
        if (rst_i) pend <= 1'b0;
        else if (mem_req_i && !pend) pend <= 1'b1;
        else if (pend)          pend <= 1'b0;
    end

    assign mem_ready_o = pend;
    assign mem_rdata_o = 32'h0;

endmodule

`default_nettype wire
