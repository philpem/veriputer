// Check the public loader above its former 10-bit limit and decode boundaries.
module tb_memory_geometry_top;
    localparam integer Words = 1537;
    localparam [31:0] End = 32'h80000000 + 4*Words;
    reg clk = 0, rst = 1, load = 0;
    reg [10:0] index = 0;
    reg [31:0] load_data = 0;
    wire trace_valid;
    wire [31:0] trace_a;
    integer cycles;
    reg saw_load = 0;
    reg saw_external_fetch = 0;

    t425_top #(.INT_RAM_WORDS(Words), .SELF_TICK(0)) dut (
        .clk_i(clk), .rst_i(rst), .tick_i(1'b0),
        .analyse_i(1'b0), .errorin_i(1'b0), .eventreq_i(1'b0),
        .boot_iptr_i(End - 4), .boot_en_i(1'b0), .bootfromrom_i(1'b0),
        .load_en_i(load), .load_widx_i(index), .load_data_i(load_data),
        .trace_valid_o(trace_valid), .trace_a_o(trace_a),
        .link0_out_ack_i(1'b0), .link0_in_d_i(8'b0), .link0_in_valid_i(1'b0),
        .link1_out_ack_i(1'b0), .link1_in_d_i(8'b0), .link1_in_valid_i(1'b0),
        .link2_out_ack_i(1'b0), .link2_in_d_i(8'b0), .link2_in_valid_i(1'b0),
        .link3_out_ack_i(1'b0), .link3_in_d_i(8'b0), .link3_in_valid_i(1'b0)
    );

    task tick;
        begin
            #1; clk = 1;
            #1; clk = 0;
            #1;
        end
    endtask

    initial begin
        tick();
        load = 1;
        index = 28;
        load_data = 32'habcdef01;
        tick();
        index = Words - 1;
        // pfix2; ldc10 yields42. Then J0 reaches the exact external boundary.
        load_data = 32'h00004a22;
        tick();
        index = Words;
        load_data = 32'hbadbad00;
        tick();
        load = 0;
        if (dut.bram.mem[28] !== 32'habcdef01)
            $fatal(1, "upper loader index aliased into first user word");
        if (dut.bram.mem[Words-1] !== 32'h00004a22)
            $fatal(1, "public loader cannot initialise last word");

        // Pure decode probes while reset holds control state. They test range
        // selectors only; the execution below uses ordinary loader/fetch paths.
        force dut.core.x_addr = End - 1;
        #1;
        if (!dut.core.x_int) $fatal(1, "last byte not internal");
        force dut.core.x_addr = End;
        #1;
        if (dut.core.x_int) $fatal(1, "first external byte decoded internal");
        force dut.core.x_addr = 32'h8000006f;
        #1;
        if (dut.core.x_int || !dut.core.x_low)
            $fatal(1, "reserved low page not separate");
        release dut.core.x_addr;
        force dut.eng_mem_addr = End - 1;
        #1;
        if (!dut.eng_int_sel) $fatal(1, "engine last byte not internal");
        force dut.eng_mem_addr = End;
        #1;
        if (dut.eng_int_sel) $fatal(1, "engine first external byte internal");
        release dut.eng_mem_addr;

        rst = 0;
        for (cycles = 0; cycles < 100; cycles = cycles + 1) begin
            tick();
            if (trace_valid && trace_a == 42) saw_load = 1;
            if (dut.cpu_mem_req && dut.cpu_mem_addr == End)
                saw_external_fetch = 1;
        end
        if (!saw_load) $fatal(1, "last-word instruction did not execute");
        if (!saw_external_fetch) $fatal(1, "fetch did not route past exact end");
        $display("top geometry1537 loader/decode/execute PASS");
        $finish;
    end
endmodule
