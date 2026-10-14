module tb_memory_startup_hold;
    reg clk = 0, rst = 1, rom = 1, boot = 0, hold = 1;
    reg [7:0] rx = 0;
    reg valid = 0, tx_ack = 0;
    wire ack, req, wr, ready, trace, boot_done, tx_valid;
    wire [7:0] tx_data;
    wire [31:0] addr, wdata, rdata, pc, a, b, c, wptr;
    wire [3:0] be, lanes;
    wire full_write;
    integer completed;
    t425_top #(.MEMORY_BACKEND(1), .INT_RAM_WORDS(32), .SELF_TICK(0)) dut(
        .clk_i(clk), .rst_i(rst), .tick_i(hold), .analyse_i(1'b0),
        .errorin_i(1'b0), .eventreq_i(1'b0), .bootfromrom_i(rom),
        .boot_iptr_i(32'h80000070), .boot_en_i(boot), .load_en_i(1'b0),
        .load_widx_i(32'b0), .load_data_i(32'b0),
        .ext_mem_req_o(req), .ext_mem_addr_o(addr), .ext_mem_wr_o(wr),
        .ext_mem_wbe_o(be), .ext_mem_wdata_o(wdata),
        .ext_mem_ready_i(ready), .ext_mem_rdata_i(rdata),
        .memory_init_hold_i(hold),
        .trace_wptr_o(wptr), .trace_c_o(c), .boot_done_o(boot_done),
        .trace_valid_o(trace), .trace_pc_o(pc), .trace_a_o(a), .trace_b_o(b),
        .link0_in_d_i(rx), .link0_in_valid_i(valid), .link0_in_ack_o(ack),
        .link0_out_d_o(tx_data), .link0_out_valid_o(tx_valid),
        .link0_out_ack_i(tx_ack), .link1_out_ack_i(1'b0),
        .link1_in_d_i(8'b0), .link1_in_valid_i(1'b0),
        .link2_out_ack_i(1'b0), .link2_in_d_i(8'b0), .link2_in_valid_i(1'b0),
        .link3_out_ack_i(1'b0), .link3_in_d_i(8'b0), .link3_in_valid_i(1'b0));
    native_memory_model memory(clk, rst, req, wr, addr, wdata, be,
                               ready, rdata, completed, lanes, full_write);
    task tick;
        begin #1; clk = 1; #1; clk = 0; #1; end
    endtask
    task reset_cpu;
        begin rst = 1; tick(); tick(); rst = 0; end
    endtask
    task held_tick;
        begin
            tick();
            if (trace || req || dut.core.fetch_ram_re_o || dut.core.cpu_ram_re_o ||
                dut.core.slice_ticks_r != 0 || dut.core.slice_count_r != 0)
                $fatal(1, "startup hold allowed CPU work");
        end
    endtask
    task send_byte(input [7:0] value);
        integer n;
        begin
            rx = value; valid = 1; #1; n = 0;
            while (!ack && n < 200) begin held_tick(); n = n + 1; end
            if (!ack) $fatal(1, "early receiver not ready");
            held_tick(); valid = 0; #1;
        end
    endtask
    task send_address;
        begin send_byte(8'h60); send_byte(0); send_byte(0); send_byte(8'h80); end
    endtask
    task next_trace(input [31:0] expected_pc, input [31:0] expected_a);
        integer n;
        begin
            tick(); n = 0;
            while (!trace && n < 500) begin tick(); n = n + 1; end
            if (!trace || pc !== expected_pc || a !== expected_a)
                $fatal(1, "released trace %h A%h expected %h A%h", pc, a, expected_pc, expected_a);
        end
    endtask
    integer n, lane;
    reg [31:0] peek;
    initial begin
        reset_cpu();
        repeat (50) held_tick();
        hold = 0;
        next_trace(32'h7ffffffe, 0);
        if (wptr !== 32'h80000070) $fatal(1, "ROM hold adopted link workspace");
        next_trace(32'h7fffff00, 42);

        // Shared raw reset is released promptly; only CPU startup stays held.
        hold = 1; rom = 0; boot = 1; reset_cpu();
        rx = 0; valid = 1; #1;
        n = 0;
        while (!ack && n < 2) begin held_tick(); n = n + 1; end
        if (!ack) $fatal(1, "control byte not accepted within two CPU cycles");
        held_tick(); valid = 0; #1;
        send_address();
        send_byte(8'h12); send_byte(8'h34); send_byte(8'h56); send_byte(8'h78);
        repeat (4) held_tick();
        send_byte(1); send_address();
        peek = 0;
        for (lane = 0; lane < 4; lane = lane + 1) begin
            n = 0;
            while (!tx_valid && n < 200) begin held_tick(); n = n + 1; end
            if (!tx_valid) $fatal(1, "engine reserved-register peek stalled");
            peek[8*lane +: 8] = tx_data;
            tx_ack = 1; held_tick(); tx_ack = 0; #1;
        end
        if (peek !== 32'h78563412) $fatal(1, "held core register poke/peek lost %h", peek);
        repeat (4) held_tick();
        send_byte(5);
        send_byte(8'hf0); send_byte(8'h22); send_byte(8'h4a);
        send_byte(8'h60); send_byte(8'h0e);
        repeat (30) held_tick();
        if (!boot_done) $fatal(1, "internal link image did not complete while held");
        hold = 0;
        // Warm ROM-to-link Reset invokes START with the actual prior I/W.
        // REV exposes the retained Wdesc in A and the ROM successor in B;
        // the independent startup hold must preserve that bootstrap context.
        next_trace(32'h80000070, 32'h80000071);
        if (b !== 32'h7fffff02) $fatal(1, "startup hold lost retained ROM Iptr %h", b);
        if (wptr !== 32'h80000078 || c !== 32'h80000010)
            $fatal(1, "independent hold changed link W/C release");
        next_trace(32'h80000071, 42);
        $display("startup hold ROM/internal link/reserved engine access PASS");
        $finish;
    end
    initial begin #100000; $fatal(1, "startup hold fixture timeout"); end
endmodule
