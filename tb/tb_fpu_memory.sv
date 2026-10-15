// Original transaction fixture using only public load, native memory and trace
// ports. No hierarchy probes: FP observations remain meaningful between commits.
module tb_fpu_memory;
    reg clk = 0, rst = 1, hold_init = 1, load = 0;
    reg [9:0] load_index = 0;
    reg [31:0] load_data = 0;
    wire req, wr, trace, fp_error;
    wire [31:0] addr, wdata, pc;
    wire [3:0] be;
    wire [63:0] fa, fb, fc;
    wire [2:0] tags;
    wire [1:0] rounding;
    reg pending = 0;
    reg [31:0] held_addr, held_data, rdata = 0;
    reg [3:0] held_be;
    reg held_wr;
    integer delay_left = 0, completed = 0;
    wire ready = pending && delay_left == 0 && !rst;
    reg [63:0] saved_fa, saved_fb, saved_fc;
    reg [2:0] saved_tags;
    reg [1:0] saved_round;
    reg saved_error;
    reg [31:0] image [0:1023];
    reg [31:0] output_low = 0, output_high = 0;
    integer mode, i, n;
    reg [31:0] read_pc, store_pc;
    string image_path;

    t425_top #(.MEMORY_BACKEND(1), .INT_RAM_WORDS(1024),
        .INCLUDE_T800_OPS(1), .INCLUDE_T805_FPU(1), .SELF_TICK(0)) dut (
        .clk_i(clk), .rst_i(rst), .tick_i(1'b0),
        .analyse_i(1'b0), .errorin_i(1'b0), .eventreq_i(1'b0),
        .bootfromrom_i(1'b0), .boot_en_i(1'b0),
        .boot_iptr_i(32'h80000070), .memory_init_hold_i(hold_init),
        .load_en_i(load), .load_widx_i(load_index), .load_data_i(load_data),
        .ext_mem_req_o(req), .ext_mem_addr_o(addr), .ext_mem_wr_o(wr),
        .ext_mem_wbe_o(be), .ext_mem_wdata_o(wdata),
        .ext_mem_ready_i(ready), .ext_mem_rdata_i(rdata),
        .trace_valid_o(trace), .trace_pc_o(pc),
        .fp_trace_fa_o(fa), .fp_trace_fb_o(fb), .fp_trace_fc_o(fc),
        .fp_trace_double_o(tags), .fp_trace_round_o(rounding),
        .fp_trace_error_o(fp_error),
        .link0_in_d_i(8'b0), .link0_in_valid_i(1'b0), .link0_out_ack_i(1'b0),
        .link1_in_d_i(8'b0), .link1_in_valid_i(1'b0), .link1_out_ack_i(1'b0),
        .link2_in_d_i(8'b0), .link2_in_valid_i(1'b0), .link2_out_ack_i(1'b0),
        .link3_in_d_i(8'b0), .link3_in_valid_i(1'b0), .link3_out_ack_i(1'b0));

    task tick;
        begin #1; clk = 1; #1; clk = 0; #1; end
    endtask
    task save_state;
        begin
            saved_fa = fa; saved_fb = fb; saved_fc = fc;
            saved_tags = tags; saved_round = rounding; saved_error = fp_error;
        end
    endtask
    task check_saved;
        begin
            if ({fa,fb,fc,tags,rounding,fp_error} !==
                {saved_fa,saved_fb,saved_fc,saved_tags,saved_round,saved_error})
                $fatal(1, "FP architectural state changed before completion or on reset");
        end
    endtask

    // Completion occurs only at ready's rising-edge handshake. Each transfer
    // takes a different number of cycles; reset cancels the captured request.
    always @(posedge clk) begin
        if (rst) pending <= 0;
        else if (!pending && req) begin
            if (completed >= 4) $fatal(1, "duplicate external transfer");
            if (addr !== (completed < 2 ? 32'h80002004 + 4*completed :
                                           32'h80002014 + 4*(completed-2)) ||
                wr !== (completed >= 2) || be !== 4'hf)
                $fatal(1, "transfer %0d wrong address/direction/lanes: %h %b %h",
                       completed, addr, wr, be);
            if ((completed == 0 || completed == 2) && rounding !== 2'd3)
                $fatal(1, "round-minus setup lost before pending operation");
            if (completed == 0) begin
                if (fa !== 64'h3ff0000000000000 || fb !== 64'h80000000 ||
                    fc !== 64'h4008000000000000 || tags !== 3'b101 || !fp_error)
                    $fatal(1, "three-slot preload/tag/error fixture failed");
            end
            if (completed == 0 || completed == 2) save_state();
            held_addr <= addr; held_data <= wdata;
            held_wr <= wr; held_be <= be;
            rdata <= completed == 0 ? 32'h12345678 : 32'h7ff81234;
            pending <= 1;
            delay_left <= 2 + completed;
        end else if (pending) begin
            if (!req || {addr,wr,be,wdata} !== {held_addr,held_wr,held_be,held_data})
                $fatal(1, "native request/payload changed while pending");
            if (trace) $fatal(1, "instruction committed while FP memory pending");
            check_saved();
            if (delay_left != 0) delay_left <= delay_left - 1;
            else begin
                if (held_wr) begin
                    if (held_data !== (completed == 2 ? 32'h12345678 : 32'h7ff81234))
                        $fatal(1, "double store word order/data wrong");
                    if (completed == 2) output_low <= held_data;
                    else output_high <= held_data;
                end
                completed <= completed + 1;
                pending <= 0;
            end
        end
    end

    initial begin
        if (!$value$plusargs("image=%s", image_path) ||
            !$value$plusargs("mode=%d", mode) ||
            !$value$plusargs("read_pc=%h", read_pc) ||
            !$value$plusargs("store_pc=%h", store_pc)) $fatal(1, "missing fixture args");
        $readmemh(image_path, image);
        tick(); tick();
        // Initialise code/data with the top-level RAM load interface.
        for (i = 28; i < 264; i = i + 1) begin
            load = 1; load_index = 10'(i); load_data = image[i]; tick();
        end
        load = 0; rst = 0; hold_init = 0;
        n = 0;
        while (n < 10000) begin
            tick(); n = n + 1;
            if ((mode == 1 && pending && completed == 1) ||
                (mode == 2 && pending && completed == 3)) begin
                // The first transfer completed physically; cancel only the
                // second outstanding transfer and architectural instruction.
                check_saved();
                rst = 1;
                repeat (5) begin
                    tick(); check_saved();
                    if (req || trace) $fatal(1, "reset retained request or commit");
                end
                if (pending || completed != (mode == 1 ? 1 : 3))
                    $fatal(1, "reset completed cancelled transfer");
                if (mode == 2 && (output_low !== 32'h12345678 || output_high !== 0))
                    $fatal(1, "cancelled store physical-write scope wrong");
                $display("FP native memory boundary PASS reset mode %0d", mode);
                $finish;
            end
            if (trace && pc == read_pc) begin
                if (completed != 2 || fa !== 64'h7ff8123412345678 ||
                    fb !== 64'h3ff0000000000000 || fc !== 64'h80000000 ||
                    tags !== 3'b011 || rounding !== 0 || !fp_error)
                    $fatal(1, "double read commit state incorrect");
            end
            if (trace && pc == store_pc) begin
                if (mode != 0 || completed != 4 ||
                    fa !== 64'h3ff0000000000000 || fb !== 64'h80000000 ||
                    fc !== 64'h80000000 || tags !== 3'b001 ||
                    rounding !== 0 || !fp_error ||
                    output_low !== 32'h12345678 || output_high !== 32'h7ff81234)
                    $fatal(1, "double store commit state incorrect");
                $display("FP native memory boundary PASS delayed transfers");
                $finish;
            end
        end
        $fatal(1, "FP boundary test timeout");
    end
endmodule
