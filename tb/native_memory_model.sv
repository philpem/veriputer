// Functional native responder: word contents and latency, not T425 bus pins.
// Two read-only ROM words provide the entry jump and a small program.
// Byte-writable SRAM occupies 0x80000000..0x800003ff. Native addresses remain
// byte addresses; word lookup ignores their bottom two bits.
module native_memory_model #(parameter integer READ_DELAY = 0) (
    input wire clk, rst, req, wr,
    input wire [31:0] addr, wdata,
    input wire [3:0] wbe,
    output wire ready,
    output reg [31:0] rdata,
    output integer completed,
    output reg [3:0] byte_lanes,
    output reg full_write
);
    reg [31:0] ram [0:255];
    reg pending = 0;
    reg [31:0] held_addr, held_data;
    reg [3:0] held_be;
    reg held_wr;
    integer delay_left, i;
    integer writes_completed = 0;

    // Ready completes the captured request on the following rising edge.
    assign ready = pending && delay_left == 0;

    initial begin
        completed = 0;
        byte_lanes = 0;
        full_write = 0;
        rdata = 0;
        for (i = 0; i < 256; i = i + 1) ram[i] = 0;
    end

    always @(posedge clk) begin
        if (rst) begin
            // Reset cancels pending work and clears observations, retaining SRAM.
            pending <= 0;
            completed <= 0;
            writes_completed <= 0;
            byte_lanes <= 0;
            full_write <= 0;
        end else if (!pending && req) begin
            pending <= 1;
            held_addr <= addr;
            held_data <= wdata;
            held_be <= wbe;
            held_wr <= wr;
            // Exercise completion one through four edges after capture.
            delay_left <= (!wr && READ_DELAY != 0) ? READ_DELAY : completed % 4;
            if ((addr & 32'hfffffffc) == 32'h7ffffffc)
                rdata <= 32'h006f4e4d;
            else if ((addr & 32'hfffffffc) == 32'h7fffff00)
                rdata <= 32'h0e604a22;
            else if (addr >= 32'h80000000 && addr < 32'h80000400)
                rdata <= ram[(addr - 32'h80000000) >> 2];
            else $fatal(1, "unexpected external address %h", addr);
        end else if (pending) begin
            if (!req || {addr, wr, wbe, wdata} !==
                        {held_addr, held_wr, held_be, held_data})
                $fatal(1, "native payload changed before completion");
            if (delay_left != 0) delay_left <= delay_left - 1;
            else begin
                pending <= 0;
                completed <= completed + 1;
                // Apply and count each write only on its completion edge.
                if (held_wr) begin
                    writes_completed <= writes_completed + 1;
                    if (held_addr < 32'h80000000)
                        $fatal(1, "write to read-only ROM");
                    if (held_be == 4'hf) full_write <= 1;
                    else byte_lanes <= byte_lanes | held_be;
                    for (i = 0; i < 4; i = i + 1) begin
                        if (held_be[i])
                            ram[(held_addr - 32'h80000000) >> 2][8*i +: 8]
                                <= held_data[8*i +: 8];
                    end
                end
            end
        end
    end
endmodule
