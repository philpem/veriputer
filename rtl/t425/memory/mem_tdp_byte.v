// Portable byte-wide, true-dual-port storage. Each port uses WRITE_FIRST
// semantics: its registered result is the new byte on a write, otherwise the
// addressed byte. This is a known M4K and Xilinx block-RAM inference template.
// Consumers that need a held last-read value select/hold the result outside
// the RAM, independently of its physical read-during-write mode.
// Keep both result updates unconditional: adding a port-enable guard to this
// template prevents M4K recognition in Quartus II 13. Logical enables and
// last-read holding therefore belong in the surrounding controller.
//
// Both ports share clk_i. The caller must exclude simultaneous writes to the
// same address. A raw read colliding with the other port's write may return
// unspecified data: the controller must not consume that result. mem_core
// qualifies accepted logical accesses while allowing inactive raw reads.
// There is no reset port: initial contents are zero and writes survive reset
// of the surrounding controller. Verilog-2001; no vendor primitive or hint.
`default_nettype none

module mem_tdp_byte #(
    parameter integer DEPTH = 1024,
    parameter integer ADDR_WIDTH = 10
)(
    input  wire                  clk_i,
    input  wire [ADDR_WIDTH-1:0] a_addr_i,
    input  wire                  a_we_i,
    input  wire [7:0]            a_wdata_i,
    output reg  [7:0]            a_rdata_o,
    input  wire [ADDR_WIDTH-1:0] b_addr_i,
    input  wire                  b_we_i,
    input  wire [7:0]            b_wdata_i,
    output reg  [7:0]            b_rdata_o
);
    reg [7:0] mem [0:DEPTH-1] /*verilator public*/;
    integer i;
    initial begin
        for (i = 0; i < DEPTH; i = i + 1) mem[i] = 8'h00;
    end

    always @(posedge clk_i) begin
        if (a_we_i) begin
            mem[a_addr_i] <= a_wdata_i;
            a_rdata_o <= a_wdata_i;
        end else begin
            a_rdata_o <= mem[a_addr_i];
        end
    end

    always @(posedge clk_i) begin
        if (b_we_i) begin
            mem[b_addr_i] <= b_wdata_i;
            b_rdata_o <= b_wdata_i;
        end else begin
            b_rdata_o <= mem[b_addr_i];
        end
    end
endmodule

`default_nettype wire
