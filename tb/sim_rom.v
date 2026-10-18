// Simulation-only ROM on the native external-memory interface.
// Images are installed while reset is asserted. Reset cancels bus activity,
// but deliberately preserves the image so CPU reset tests need no reloading.
`default_nettype none
module sim_rom #(
    parameter integer READ_LATENCY = 2
)(
    input wire clk_i,
    input wire rst_i,
    input wire rom_load_en_i,
    input wire [13:0] rom_load_widx_i,
    input wire [31:0] rom_load_data_i,
    input wire mem_req_i,
    input wire [31:0] mem_addr_i,
    input wire mem_wr_i,
    input wire [3:0] mem_wbe_i,
    input wire [31:0] mem_wdata_i,
    output reg mem_ready_o,
    output reg [31:0] mem_rdata_o
);
    reg [31:0] words [0:16383];
    reg active_r;
    reg completed_r;
    integer remaining_r;
    reg [31:0] addr_r;
    integer index;

    initial begin
        if (READ_LATENCY < 1) $fatal(1, "sim_rom READ_LATENCY must be positive");
        for (index = 0; index < 16384; index = index + 1)
            words[index] = 32'h0000_0000;
    end

    // ready is held through its sampling edge, then cleared. completed_r
    // requires a request-low edge before accepting another transaction; the
    // master's request therefore cannot accidentally complete twice.
    always @(posedge clk_i) begin
        if (rom_load_en_i) begin
            if (!rst_i) $fatal(1, "sim_rom image load requires reset");
            words[rom_load_widx_i] <= rom_load_data_i;
        end
        if (rst_i) begin
            mem_ready_o <= 1'b0;
            mem_rdata_o <= 32'b0;
            active_r <= 1'b0;
            completed_r <= 1'b0;
            remaining_r <= 0;
            addr_r <= 32'b0;
        end else if (!mem_req_i) begin
            if (active_r) $fatal(1, "sim_rom request withdrawn before completion");
            mem_ready_o <= 1'b0;
            completed_r <= 1'b0;
        end else if (!active_r && !completed_r) begin
            if (mem_wr_i) $fatal(1, "sim_rom CPU write at %08x", mem_addr_i);
            if (mem_addr_i[31:16] != 16'h7fff)
                $fatal(1, "sim_rom address outside ROM window: %08x", mem_addr_i);
            addr_r <= mem_addr_i;
            mem_rdata_o <= words[mem_addr_i[15:2]];
            active_r <= 1'b1;
            remaining_r <= READ_LATENCY - 1;
            if (READ_LATENCY == 1) mem_ready_o <= 1'b1;
        end else if (active_r) begin
            if (mem_wr_i || mem_addr_i != addr_r)
                $fatal(1, "sim_rom request changed before completion");
            if (mem_ready_o) begin
                mem_ready_o <= 1'b0;
                active_r <= 1'b0;
                completed_r <= 1'b1;
            end else if (remaining_r == 1) begin
                mem_ready_o <= 1'b1;
                remaining_r <= 0;
            end else begin
                remaining_r <= remaining_r - 1;
            end
        end
    end
endmodule
`default_nettype wire
