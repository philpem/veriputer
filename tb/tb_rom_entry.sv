// Functional external ROM behind the ordinary memif, not a Phase 8 bus model.
module mem_ext (
    input wire clk_i, rst_i, mem_req_i, mem_wr_i,
    input wire [31:0] mem_addr_i, mem_wdata_i,
    input wire [3:0] mem_wbe_i,
    output wire mem_ready_o,
    output reg [31:0] mem_rdata_o
);
    reg pending = 0;
    reg start_program = 0;
    always @(posedge clk_i) begin
        if (rst_i) pending <= 0;
        else if (mem_req_i && !pending) begin
            pending <= 1;
            case (mem_addr_i)
                // Bottom bytes deliberately contain different LDCs. Starting
                // there must fail before the intended NFIX15/J0 at FE/FF.
                32'h7ffffffc: mem_rdata_o <= 32'h006f4e4d;
                32'h7fffff00: mem_rdata_o <= start_program ? 32'h00ff2f21
                                                          : 32'h0e604a22;
                default: mem_rdata_o <= 0;
            endcase
        end else if (pending) pending <= 0;
    end
    assign mem_ready_o = pending;
endmodule

module rom_entry_case #(
    parameter integer Fast = 0,
    parameter integer Accurate = 0
)(output reg done = 0);
    reg clk = 0, rst = 1, rom = 0, analyse = 0, boot = 0, load = 0;
    reg [9:0] load_index = 28;
    reg [31:0] load_data = 32'h0e604a22;
    reg [7:0] rx_data = 0;
    reg rx_valid = 0;
    wire rx_ack;
    wire trace_valid;
    wire [31:0] pc, op, a, b, c, wptr;
    wire [3:0] fn;
    reg saw_fetch_word = 0;
    integer n;

    t425_top #(
        .INCLUDE_T800_OPS(1), .INCLUDE_T805_FPU(0), .SELF_TICK(0),
        .ACCURATE_INSTRUCTION_TIMING(Accurate),
        .MUL_ALGORITHM(Fast ? 2 : 0), .DIV_ALGORITHM(Fast ? 2 : 0),
        .SHIFT_ALGORITHM(Fast), .NORM_ALGORITHM(Fast),
        .BITCNT_ALGORITHM(Fast), .MOVE2D_ALGORITHM(Fast)
    ) dut (
        .memory_init_hold_i(1'b0),
        .clk_i(clk), .rst_i(rst), .tick_i(1'b0), .analyse_i(analyse),
        .errorin_i(1'b0), .eventreq_i(1'b0), .bootfromrom_i(rom),
        .boot_iptr_i(32'h80000070), .boot_en_i(boot),
        .load_en_i(load), .load_widx_i(load_index), .load_data_i(load_data),
        .trace_valid_o(trace_valid), .trace_pc_o(pc), .trace_fn_o(fn),
        .trace_op_o(op), .trace_a_o(a), .trace_b_o(b), .trace_c_o(c), .trace_wptr_o(wptr),
        .link0_in_d_i(rx_data), .link0_in_valid_i(rx_valid), .link0_in_ack_o(rx_ack),
        .link0_out_ack_i(1'b0), .link1_out_ack_i(1'b0),
        .link1_in_d_i(8'b0), .link1_in_valid_i(1'b0),
        .link2_out_ack_i(1'b0), .link2_in_d_i(8'b0), .link2_in_valid_i(1'b0),
        .link3_out_ack_i(1'b0), .link3_in_d_i(8'b0), .link3_in_valid_i(1'b0)
    );

    task tick;
        begin
            #1; clk = 1;
            #1; clk = 0;
            #1;
            if (!rst && dut.bus_req && dut.bus_addr == 32'h7ffffffc)
                saw_fetch_word = 1;
        end
    endtask

    task reset_cpu;
        begin
            rst = 1;
            saw_fetch_word = 0;
            tick(); tick(); tick();
            rst = 0;
        end
    endtask

    task next_trace;
        input [31:0] expected_pc, expected_op, expected_a, expected_wptr;
        input [3:0] expected_fn;
        integer count;
        begin
            count = 0;
            tick();
            while (!trace_valid && count < 300) begin
                tick();
                count = count + 1;
            end
            if (!trace_valid || pc !== expected_pc || op !== expected_op ||
                a !== expected_a || wptr !== expected_wptr || fn !== expected_fn)
                $fatal(1, "fast%0d accurate%0d trace pc%h fn%h op%h a%h w%h expected pc%h op%h",
                       Fast, Accurate, pc, fn, op, a, wptr, expected_pc, expected_op);
        end
    endtask

    task rom_jump;
        input [31:0] expected_a;
        begin
            next_trace(32'h7ffffffe, 32'hffffff00, expected_a, 32'h80000070, 0);
            if (!saw_fetch_word) $fatal(1, "ROM entry did not fetch aligned FC word");
        end
    endtask

    task send_byte;
        input [7:0] value;
        integer count;
        begin
            rx_data = value;
            rx_valid = 1;
            #1;
            count = 0;
            while (!rx_ack && count < 500) begin
                tick();
                count = count + 1;
            end
            if (!rx_ack) $fatal(1, "link boot receive timeout");
            tick();
            rx_valid = 0;
            #1;
        end
    endtask

    initial begin
        // Ordinary entry still starts at MemStart and retains ENTRY_WPTR.
        load = 1;
        tick();
        load = 0;
        reset_cpu();
        next_trace(32'h80000070, 42, 42, 32'h80001000, 4);

        rom = 1;
        reset_cpu();
        rom_jump(0);
        next_trace(32'h7fffff00, 42, 42, 32'h80000070, 4);

        // START must re-enter byte FE, as must a subsequent external reset.
        dut.gen_non_native_memory.gen_legacy_stub.ext.start_program = 1;
        reset_cpu();
        rom_jump(0);
        next_trace(32'h7fffff00, 32'h1ff, 0, 32'h80000070, 4'hf);
        dut.gen_non_native_memory.gen_legacy_stub.ext.start_program = 0;
        // START hands caller Iptr/Wdesc to A/B; the backward ROM-entry
        // jump preserves those registers (Harriman appendix, section 6).
        rom_jump(32'h7fffff03);
        if (b !== 32'h80000071 || c !== 0)
            $fatal(1, "ROM START caller Wdesc/C handoff changed");
        next_trace(32'h7fffff00, 42, 42, 32'h80000070, 4);

        reset_cpu();
        rom_jump(0);
        next_trace(32'h7fffff00, 42, 42, 32'h80000070, 4);

        // Analyse reset holds the ROM entry; dropping Analyse releases FE.
        analyse = 1;
        reset_cpu();
        for (n = 0; n < 16; n = n + 1) begin
            tick();
            if (trace_valid || dut.bus_req) $fatal(1, "Analyse ROM hold escaped");
        end
        analyse = 0;
        rom_jump(0);

        // Genuine link bootstrap still selects MemStart, image-top W and C.
        rom = 0;
        boot = 1;
        reset_cpu();
        for (n = 0; n < 8; n = n + 1) begin
            tick();
            if (trace_valid) $fatal(1, "link bootstrap hold escaped");
        end
        send_byte(5);
        send_byte(8'hf0); send_byte(8'h22); send_byte(8'h4a);
        send_byte(8'h60); send_byte(8'h0e);
        // REV leaves C untouched, exposing the boot channel before LDC pops it.
        // This is a warm hardware reset into link boot. Reset invokes START
        // with the previous ROM I/W; REV exposes the retained Wdesc in A.
        next_trace(32'h80000070, 0, 32'h80000071, 32'h80000078, 4'hf);
        if (b !== 32'h7fffff00) $fatal(1, "ROM-to-link reset lost live Iptr");
        if (c !== 32'h80000010) $fatal(1, "link bootstrap C changed");
        next_trace(32'h80000071, 42, 42, 32'h80000078, 4);
        $display("ROM entry fast%0d accurate%0d reset/start/Analyse/link PASS", Fast, Accurate);
        done = 1;
    end
endmodule

module tb_rom_entry;
    wire [3:0] done;
    rom_entry_case #(0, 0) c0(done[0]);
    rom_entry_case #(0, 1) c1(done[1]);
    rom_entry_case #(1, 0) c2(done[2]);
    rom_entry_case #(1, 1) c3(done[3]);
    initial begin
        wait (&done);
        $finish;
    end
endmodule
