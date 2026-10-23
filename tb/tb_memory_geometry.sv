// A single simulation checks independent RAM geometries at their final word.
module memory_geometry_case #(
    parameter integer Words = 1001
)(
    output reg done = 0
);
    reg clk = 0, rst = 0, cpu_write = 0;
    reg [31:0] cpu_write_data = 0;
    reg [31:0] cpu_addr = 0, engine_addr = 0, fetch_addr = 0;
    reg cpu_fast_read = 0, engine_req = 0, fetch_read = 0;
    wire [31:0] cpu_data, engine_data, fetch_data;
    wire engine_ready, fetch_ready;

    mem_core #(.INT_RAM_WORDS(Words)) ram (
        .clk_i(clk), .rst_i(rst),
        .cpu_ram_addr_i(cpu_addr), .cpu_ram_re_i(1'b0),
        .cpu_ram_fre_i(cpu_fast_read), .cpu_ram_we_i(1'b0),
        .cpu_ram_fwe_i(cpu_write), .cpu_ram_be_i(4'b1111),
        .cpu_ram_wdata_i(cpu_write_data), .cpu_ram_ready_o(), .cpu_ram_rdata_o(cpu_data),
        .eng_mem_addr_i(engine_addr), .eng_mem_req_i(engine_req),
        .eng_mem_wr_i(1'b0), .eng_mem_wbe_i(4'b1111),
        .eng_mem_wdata_i(32'b0), .eng_mem_ready_o(engine_ready),
        .eng_mem_rdata_o(engine_data),
        .fetch_addr_i(fetch_addr), .fetch_re_i(fetch_read),
        .fetch_ready_o(fetch_ready), .fetch_rdata_o(fetch_data)
    );

    task tick;
        begin
            #1; clk = 1;
            #1; clk = 0;
            #1;
        end
    endtask

    initial begin
        rst = 1;
        tick();
        rst = 0;
        if (Words == 0) begin
            // With no internal RAM, the bare memory retains its idle placeholder.
            // The removed loader-specific index rejection has no CPU analogue.
            if (ram.peek_word(0) !== 0) $fatal(1, "zero RAM placeholder changed");
        end else begin
            cpu_write = 1;
            cpu_addr = 32'h80000000;
            cpu_write_data = 32'habcdef01;
            tick();
            cpu_addr = 32'h80000000 + 4*(Words - 1);
            cpu_write_data = 32'hf00d4321;
            tick();
            cpu_write = 0;

            cpu_addr = 32'h80000000 + 4*(Words - 1);
            cpu_fast_read = 1;
            tick();
            cpu_fast_read = 0;
            if (cpu_data !== 32'hf00d4321)
                $fatal(1, "WORDS %0d: last write/A failed %h", Words, cpu_data);

            engine_addr = cpu_addr;
            engine_req = 1;
            tick();
            engine_req = 0;
            if (!engine_ready || engine_data !== 32'hf00d4321)
                $fatal(1, "WORDS %0d: engine failed", Words);
            tick();

            fetch_addr = cpu_addr;
            fetch_read = 1;
            tick();
            fetch_read = 0;
            if (!fetch_ready || fetch_data !== 32'hf00d4321)
                $fatal(1, "WORDS %0d: fetch failed", Words);
            tick();

            rst = 1;
            tick();
            rst = 0;
            cpu_fast_read = 1;
            tick();
            cpu_fast_read = 0;
            if (cpu_data !== 32'hf00d4321)
                $fatal(1, "WORDS %0d: reset failed", Words);

            if (Words > 1) begin
                // A real write to the highest word must not alias word zero.
                cpu_addr = 32'h80000000;
                cpu_fast_read = 1;
                tick();
                cpu_fast_read = 0;
                if (cpu_data !== 32'habcdef01)
                    $fatal(1, "WORDS %0d: last-word write aliased zero %h", Words, cpu_data);
            end
        end
        $display("geometry %0d PASS", Words);
        done = 1;
    end
endmodule

module tb_memory_geometry;
    wire [14:0] done;
    memory_geometry_case #(1) c0(done[0]);
    memory_geometry_case #(3) c1(done[1]);
    memory_geometry_case #(29) c2(done[2]);
    memory_geometry_case #(33) c3(done[3]);
    memory_geometry_case #(257) c4(done[4]);
    memory_geometry_case #(1001) c5(done[5]);
    memory_geometry_case #(1024) c6(done[6]);
    memory_geometry_case #(1537) c7(done[7]);
    memory_geometry_case #(4097) c8(done[8]);
    memory_geometry_case #(8193) c9(done[9]);
    memory_geometry_case #(0) c10(done[10]);
    memory_geometry_case #(2) c11(done[11]);
    memory_geometry_case #(27) c12(done[12]);
    memory_geometry_case #(28) c13(done[13]);
    memory_geometry_case #(31) c14(done[14]);

    initial begin
        wait (&done);
        $finish;
    end
endmodule
