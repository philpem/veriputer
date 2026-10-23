// Native ROM entry, START and reset qualification using immutable simulation ROM.
module rom_entry_case #(
    parameter integer Fast = 0,
    parameter integer Accurate = 0
)(output reg done = 0);
    reg clk = 0, rst = 1, rom = 0, analyse = 0, boot = 1;
    reg rom_load = 0;
    reg [13:0] rom_index = 0;
    reg [31:0] rom_data = 0;
    wire mem_req, mem_wr, mem_ready, cpu_write;
    wire [31:0] mem_addr, mem_wdata, mem_rdata;
    wire [3:0] mem_be;
    integer trace_file;
    sim_rom memory(.clk_i(clk),.rst_i(rst),
        .rom_load_en_i(rom_load),.rom_load_widx_i(rom_index),.rom_load_data_i(rom_data),
        .mem_req_i(mem_req),.mem_wr_i(mem_wr),.mem_addr_i(mem_addr),
        .mem_wdata_i(mem_wdata),.mem_wbe_i(mem_be),
        .mem_ready_o(mem_ready),.mem_rdata_o(mem_rdata));
    reg [7:0] rx_data = 0;
    reg rx_valid = 0;
    wire rx_ack;
    wire trace_valid;
    wire [31:0] pc, op, a, b, c, wptr;
    wire [3:0] fn;
    reg saw_fetch_word = 0;
    integer n;

    t425_top #(
        .ENABLE_OBSERVATION(1),
        .MEMORY_BACKEND(1), .INCLUDE_T800_OPS(1), .INCLUDE_T805_FPU(0), .SELF_TICK(0),
        .ACCURATE_INSTRUCTION_TIMING(Accurate),
        .MUL_ALGORITHM(Fast ? 2 : 0), .DIV_ALGORITHM(Fast ? 2 : 0),
        .SHIFT_ALGORITHM(Fast), .NORM_ALGORITHM(Fast),
        .BITCNT_ALGORITHM(Fast), .MOVE2D_ALGORITHM(Fast)
    ) dut (
        .memory_init_hold_i(1'b0),
        .ext_mem_req_o(mem_req),.ext_mem_wr_o(mem_wr),.ext_mem_addr_o(mem_addr),
        .ext_mem_wdata_o(mem_wdata),.ext_mem_wbe_o(mem_be),
        .ext_mem_ready_i(mem_ready),.ext_mem_rdata_i(mem_rdata),
        .wr_valid_o(cpu_write),
        .clk_i(clk), .rst_i(rst), .tick_i(1'b0), .analyse_i(analyse),
        .errorin_i(1'b0), .eventreq_i(1'b0), .bootfromrom_i(rom),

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
            if (!rst && cpu_write) $fatal(1,"unexpected CPU write in register-only entry fixture");
            if (!rst && trace_valid) begin
                $fdisplay(trace_file,"{\"pc\":%0d,\"fn\":%0d,\"op\":%0d,\"A\":%0d,\"B\":%0d,\"C\":%0d,\"Wptr\":%0d,\"writes\":[]}",pc,fn,op,a,b,c,wptr);
                $fflush(trace_file);
            end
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

    task load_rom_word(input [13:0] index, input [31:0] value);
        begin
            if (!rst) $fatal(1,"ROM image loading requires reset");
            rom_load=1;rom_index=index;rom_data=value;tick();rom_load=0;
        end
    endtask

    initial begin
        trace_file=$fopen($sformatf("trace_fast%0d_accurate%0d.jsonl",Fast,Accurate),"w");
        if(!trace_file)$fatal(1,"cannot open entry trace");
        // Distinct FC/FD LDCs must not execute before the entry at FE/FF.
        load_rom_word(14'd16383,32'h006f4e4d);
        load_rom_word(14'd16320,32'h0e604a22);
        reset_cpu();
        // Ordinary CPU entry now uses the genuine count-load boot path.
        send_byte(5);
        send_byte(8'hf0);send_byte(8'h22);send_byte(8'h4a);
        send_byte(8'h60);send_byte(8'h0e);
        // Section3.5 permits raising the pin immediately after the last byte.
        // The selected link mode must survive until its W/C/PC handoff.
        rom = 1;
        next_trace(32'h80000070,0,0,32'h80000078,4'hf);
        if(c!==32'h80000010)$fatal(1,"cold link boot lost channel descriptor");
        next_trace(32'h80000071,42,42,32'h80000078,4);
        boot = 0;

        rom = 1;
        reset_cpu();
        rom_jump(0);
        // ROM selection remains latched after its first access, even low pin.
        rom = 0;
        next_trace(32'h7fffff00, 42, 42, 32'h80000070, 4);

        // START must re-enter byte FE, as must a subsequent external reset.
        rom=1;
        rst=1;
        load_rom_word(14'd16320,32'h00ff2f21);
        reset_cpu();
        rom_jump(0);
        next_trace(32'h7fffff00, 32'h1ff, 0, 32'h80000070, 4'hf);
        // START hands caller Iptr/Wdesc to A/B; the backward ROM-entry
        // jump preserves those registers (Harriman appendix, section 6).
        rom_jump(32'h7fffff03);
        if (b !== 32'h80000071 || c !== 0)
            $fatal(1, "ROM START caller Wdesc/C handoff changed");
        // Restore the next scenario's ROM image only while held in reset.
        // START re-entry above executed against the unchanged START image.
        rst=1;
        load_rom_word(14'd16320,32'h0e604a22);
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
        rom = 1;
        // REV leaves C untouched, exposing the boot channel before LDC pops it.
        // This is a warm hardware reset into link boot. Reset invokes START
        // with the previous ROM I/W; REV exposes the retained Wdesc in A.
        next_trace(32'h80000070, 0, 32'h80000071, 32'h80000078, 4'hf);
        if (b !== 32'h7fffff00) $fatal(1, "ROM-to-link reset lost live Iptr");
        if (c !== 32'h80000010) $fatal(1, "link bootstrap C changed");
        next_trace(32'h80000071, 42, 42, 32'h80000078, 4);
        // A new physical reset samples low again. After receiving START,
        // raise the pin: link entry must finish, then START must sample high.
        rom = 0;
        reset_cpu();
        send_byte(3);
        send_byte(8'h21); send_byte(8'h2f); send_byte(8'hff);
        rom = 1;
        n = 0;
        tick();
        while (!trace_valid && n < 300) begin tick(); n = n + 1; end
        if (!trace_valid || pc !== 32'h80000070 || fn !== 4'hf ||
            op !== 32'h1ff || wptr !== 32'h80000074 || c !== 32'h80000010)
            $fatal(1,"link START did not retain count-load entry before resampling");
        rom_jump(32'h80000073);
        if (b !== 32'h80000075 || c !== 32'h80000010)
            $fatal(1,"link-to-ROM START lost caller workspace/channel handoff");
        next_trace(32'h7fffff00, 42, 42, 32'h80000070, 4);
        $display("BootFromROM sampled pins fast%0d accurate%0d PASS", Fast, Accurate);
        $display("ROM entry fast%0d accurate%0d reset/start/Analyse/link PASS", Fast, Accurate);
        $fclose(trace_file);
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
