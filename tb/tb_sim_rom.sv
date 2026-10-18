// Standalone protocol checks for the simulation ROM; not production RTL.
`default_nettype none
module tb_sim_rom #(
    parameter integer READ_LATENCY = 2
);
    reg clk = 0;
    reg rst = 1;
    reg load_en = 0;
    reg [13:0] load_index = 0;
    reg [31:0] load_data = 0;
    reg req = 0;
    reg [31:0] addr = 0;
    wire ready;
    wire [31:0] data;
    integer elapsed;

    sim_rom #(.READ_LATENCY(READ_LATENCY)) dut (
        .clk_i(clk), .rst_i(rst),
        .rom_load_en_i(load_en), .rom_load_widx_i(load_index),
        .rom_load_data_i(load_data), .mem_req_i(req), .mem_addr_i(addr),
        .mem_wr_i(1'b0), .mem_wbe_i(4'b0), .mem_wdata_i(32'b0),
        .mem_ready_o(ready), .mem_rdata_o(data)
    );

    task clock_edge;
        begin
            clk = 0;
            #5;
            clk = 1;
            #5;
            clk = 0;
        end
    endtask

    // A response is sampled immediately before a rising edge, as the native
    // master does. Registered ready becomes visible during the prior cycle.
    task read_word;
        input [31:0] address;
        input [31:0] expected;
        begin
            addr = address;
            req = 1;
            clock_edge(); // request acceptance
            for (elapsed = 1; elapsed <= READ_LATENCY; elapsed = elapsed + 1) begin
                if (ready !== (elapsed == READ_LATENCY))
                    $fatal(1, "response latency mismatch at edge %0d", elapsed);
                if (data !== expected)
                    $fatal(1, "response data changed: %08x expected %08x", data, expected);
                clock_edge();
            end
            // Keep the original request asserted past completion: one request
            // must yield precisely one completion, and stable response data.
            repeat (3) begin
                if (ready !== 1'b0 || data !== expected)
                    $fatal(1, "repeated completion or unstable response");
                clock_edge();
            end
            req = 0;
            clock_edge();
        end
    endtask

    initial begin
        clock_edge();
        load_en = 1;
        load_index = 14'd7;
        load_data = 32'h12345678;
        clock_edge();
        load_index = 14'd16383;
        load_data = 32'hfedcba98;
        clock_edge();
        load_en = 0;
        rst = 0;
        read_word(32'h7fff001f, 32'h12345678);
        read_word(32'h7ffffffe, 32'hfedcba98);

        // Reset before the completion sampling edge, including latency-one
        // configurations where ready has already become visible.
        req = 1;
        addr = 32'h7fff001c;
        clock_edge();
        rst = 1;
        clock_edge();
        if (ready !== 1'b0) $fatal(1, "reset did not cancel response");
        req = 0;
        clock_edge();
        rst = 0;
        read_word(32'h7fff001c, 32'h12345678);
        read_word(32'h7fffffff, 32'hfedcba98);
        $display("PASS sim_rom READ_LATENCY=%0d", READ_LATENCY);
        $finish;
    end
endmodule
`default_nettype wire
