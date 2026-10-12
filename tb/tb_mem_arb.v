// tb_mem_arb - self-checking harness wrapper for mem_arb (stage B2).
//
// Instantiates the arbiter with a small behavioural 2-cycle backend (the same
// req->ready shape as mem_bram) and brings the master/backend request signals
// out so the C++ harness can drive both masters and observe the sequencing.
// This is test support (tb/, not synthesizable core RTL). The harness checks
// CPU priority on ties, no starvation, and that a granted transfer is never
// stolen by a late CPU request.

`default_nettype none

module tb_mem_arb (
    input  wire        clk_i,
    input  wire        rst_i,
    // A backend may leave ready high after an earlier response.
    input  wire        backend_hold_ready_i,

    input  wire        cpu_req_i,
    input  wire [31:0] cpu_addr_i,
    input  wire        cpu_wr_i,
    input  wire [3:0]  cpu_wbe_i,
    input  wire [31:0] cpu_wdata_i,
    output wire        cpu_ready_o,
    output wire [31:0] cpu_rdata_o,

    input  wire        eng_req_i,
    input  wire [31:0] eng_addr_i,
    input  wire        eng_wr_i,
    input  wire [3:0]  eng_wbe_i,
    input  wire [31:0] eng_wdata_i,
    output wire        eng_ready_o,
    output wire [31:0] eng_rdata_o,

    output wire        eng_wr_o,
    output wire [31:0] eng_waddr_o,
    output wire [3:0]  eng_wbe_o,
    output wire [31:0] eng_wdata_o,

    output wire        mem_req_o,
    output wire [31:0] mem_addr_o,
    output wire        mem_wr_o,
    output wire [3:0]  mem_wbe_o,
    output wire [31:0] mem_wdata_o
);

    wire mem_ready;
    wire [31:0] mem_rdata;

    mem_arb dut (
        .clk_i      (clk_i),
        .rst_i      (rst_i),
        .cpu_req_i  (cpu_req_i),
        .cpu_addr_i (cpu_addr_i),
        .cpu_wr_i   (cpu_wr_i),
        .cpu_wbe_i  (cpu_wbe_i),
        .cpu_wdata_i(cpu_wdata_i),
        .cpu_ready_o(cpu_ready_o),
        .cpu_rdata_o(cpu_rdata_o),
        .eng_req_i  (eng_req_i),
        .eng_addr_i (eng_addr_i),
        .eng_wr_i   (eng_wr_i),
        .eng_wbe_i  (eng_wbe_i),
        .eng_wdata_i(eng_wdata_i),
        .eng_ready_o(eng_ready_o),
        .eng_rdata_o(eng_rdata_o),
        .eng_wr_o   (eng_wr_o),
        .eng_waddr_o(eng_waddr_o),
        .eng_wbe_o  (eng_wbe_o),
        .eng_wdata_o(eng_wdata_o),
        .mem_req_o  (mem_req_o),
        .mem_addr_o (mem_addr_o),
        .mem_wr_o   (mem_wr_o),
        .mem_wbe_o  (mem_wbe_o),
        .mem_wdata_o(mem_wdata_o),
        .mem_ready_i(mem_ready),
        .mem_rdata_i(mem_rdata)
    );

    // behavioural backend: register on the request cycle, ready the next
    reg        pend;
    reg [31:0] rd;
    always @(posedge clk_i) begin
        if (rst_i) begin
            pend <= 1'b0;
            rd   <= 32'h0;
        end else if (mem_req_o && !pend) begin
            pend <= 1'b1;
            rd   <= mem_addr_o + 32'h1000;
        end else if (pend) begin
            pend <= 1'b0;
        end
    end
    assign mem_ready = pend || backend_hold_ready_i;
    assign mem_rdata = rd;

endmodule

`default_nettype wire
