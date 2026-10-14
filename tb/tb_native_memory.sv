// All requests originate at public top ports; no backend signals are forced.
// Default zero user RAM sends code and workspace traffic externally. Depth 30
// places the first eight bootstrap bytes internally and crosses the exact
// boundary for the last three; workspace remains external. Reserved
// architectural state remains separate from the configurable user RAM.
module tb_native_memory #(parameter integer RAM_WORDS = 0);
    localparam integer INTERNAL_BOOT_BYTES = (4 * RAM_WORDS > 112)
        ? ((4 * RAM_WORDS - 112 > 11) ? 11 : 4 * RAM_WORDS - 112) : 0;
    localparam integer EXTERNAL_BOOT_BYTES = 11 - INTERNAL_BOOT_BYTES;
    reg clk = 0, rst = 1, rom = 1, boot = 0;
    reg [7:0] rx = 0;
    reg valid = 0;
    wire ack, req, wr, ready, trace;
    wire [31:0] addr, wdata, rdata, pc, a, b, c;
    wire [3:0] be;
    wire [3:0] lanes;
    wire full_write;
    integer completed;
    t425_top #(.MEMORY_BACKEND(1), .INT_RAM_WORDS(RAM_WORDS), .SELF_TICK(0)) dut(
        .memory_init_hold_i(1'b0),
        .clk_i(clk), .rst_i(rst), .tick_i(1'b0), .analyse_i(1'b0),
        .errorin_i(1'b0), .eventreq_i(1'b0), .bootfromrom_i(rom),
        .boot_iptr_i(32'h80000070), .boot_en_i(boot), .load_en_i(1'b0),
        .load_widx_i(32'b0), .load_data_i(32'b0),
        .ext_mem_req_o(req), .ext_mem_addr_o(addr), .ext_mem_wr_o(wr),
        .ext_mem_wbe_o(be), .ext_mem_wdata_o(wdata),
        .ext_mem_ready_i(ready), .ext_mem_rdata_i(rdata),
        .trace_valid_o(trace), .trace_pc_o(pc), .trace_a_o(a), .trace_b_o(b), .trace_c_o(c),
        .link0_in_d_i(rx), .link0_in_valid_i(valid), .link0_in_ack_o(ack),
        .link0_out_ack_i(1'b0), .link1_out_ack_i(1'b0),
        .link1_in_d_i(8'b0), .link1_in_valid_i(1'b0),
        .link2_out_ack_i(1'b0), .link2_in_d_i(8'b0), .link2_in_valid_i(1'b0),
        .link3_out_ack_i(1'b0), .link3_in_d_i(8'b0), .link3_in_valid_i(1'b0));
    native_memory_model memory(clk, rst, req, wr, addr, wdata, be, ready, rdata,
                               completed, lanes, full_write);
    task tick;
        begin
            #1; clk = 1;
            #1; clk = 0;
            #1;
        end
    endtask

    task reset_cpu;
        begin
            rst = 1;
            tick(); tick(); tick();
            rst = 0;
        end
    endtask

    task next_trace(input [31:0] expected_pc, input [31:0] expected_a);
        integer n;
        begin
            tick();
            n = 0;
            while (!trace && n < 2000) begin
                tick();
                n = n + 1;
            end
            if (!trace || pc !== expected_pc || a !== expected_a)
                $fatal(1, "trace pc %h a %h expected %h %h",
                       pc, a, expected_pc, expected_a);
        end
    endtask

    task send_byte(input [7:0] value);
        integer n;
        begin
            rx = value;
            valid = 1;
            #1;
            n = 0;
            while (!ack && n < 2000) begin
                tick();
                n = n + 1;
            end
            if (!ack) $fatal(1, "bootstrap ack timeout");
            tick();
            valid = 0;
            #1;
        end
    endtask

    integer n;
    initial begin
        reset_cpu();
        // Reset cancels a captured transaction before its completion edge.
        n = 0;
        while (!req && n < 100) begin
            tick();
            n = n + 1;
        end
        if (!req) $fatal(1, "ROM request timeout");
        tick();
        reset_cpu();
        if (completed != 0) $fatal(1, "reset did not cancel pending request");
        next_trace(32'h7ffffffe, 0);
        next_trace(32'h7fffff00, 42);
        if (completed < 2) $fatal(1, "ROM transactions missing");
        rom = 0;
        boot = 1;
        reset_cpu();
        send_byte(11);
        // LDC42; STL0; LDL0; five LDC0 instructions; STOPP.
        send_byte(8'h22); send_byte(8'h4a); send_byte(8'hd0);
        send_byte(8'h70);
        send_byte(8'h40); send_byte(8'h40); send_byte(8'h40);
        send_byte(8'h40); send_byte(8'h40); send_byte(8'h21); send_byte(8'hf5);
        next_trace(32'h80000070, 42);
        // Warm Reset transfers the ROM successor/Wdesc into bootstrap A/B.
        // LDC42 pushes that context into B/C; STL0 restores the prior Iptr.
        if (b !== 32'h7fffff02 || c !== 32'h80000071)
            $fatal(1, "native bootstrap lost retained ROM context");
        next_trace(32'h80000072, 32'h7fffff02);
        next_trace(32'h80000073, 42);
        if (lanes !== (RAM_WORDS == 30 ? 4'h7 : 4'hf) || !full_write) $fatal(1, "byte/full writes missing");
        if (memory.ram[31] !== 42) $fatal(1, "SRAM full word write failed");
        // No outstanding transaction may be duplicated while the CPU stops.
        for (n = 0; n < 50; n = n + 1) tick();
        if (memory.writes_completed != EXTERNAL_BOOT_BYTES + 2)
            $fatal(1, "expected %0d external bootstrap, STL and STOPP writes, got %0d",
                   EXTERNAL_BOOT_BYTES + 2, memory.writes_completed);
        $display("native ROM/bootstrap/SRAM variable latency PASS");
        $finish;
    end
    initial begin
        #100000;
        $fatal(1, "native test timeout");
    end
endmodule
