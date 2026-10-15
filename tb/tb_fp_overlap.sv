// Original CPU/FPU progress fixture using only public load and trace ports.
// Completion is independent of CPU commit: integer work must make progress
// during division, while a following FP store interlocks with that division.
module tb_fp_overlap;
    reg clk = 0, rst = 1, hold_init = 1, load = 0;
    reg [9:0] load_index = 0;
    reg [31:0] load_data = 0;
    wire trace, fp_issue, fp_complete, fp_error, error_pin, fatal_error, halted;
    wire [31:0] pc, op, complete_pc, complete_op, cpu_a;
    wire [3:0] fn;
    wire [63:0] fa, fb, fc;
    wire [2:0] tags;
    wire [1:0] rounding;
    wire write_valid;
    wire [31:0] write_addr, write_data;
    reg [31:0] image [0:1023];
    reg [31:0] divide_pc, marker_pc, readback_pc, fp_store_pc, test_fp_pc, test_cpu_pc;
    reg [63:0] expected, saved_fa, saved_fb, saved_fc;
    reg [2:0] saved_tags;
    reg pending = 0;
    reg saw_marker = 0, saw_store = 0, saw_readback = 0;
    reg saw_fp_test = 0, saw_cpu_test = 0;
    reg [31:0] output_low = 0, output_high = 0;
    integer precision, i, cycles, integer_commits = 0;
    integer divisions_issued = 0, divisions_completed = 0;
    string image_path;

    t425_top #(.INT_RAM_WORDS(1024), .INCLUDE_T800_OPS(1),
        .INCLUDE_T805_FPU(1), .SELF_TICK(0)) dut (
        .clk_i(clk), .rst_i(rst), .tick_i(1'b0),
        .analyse_i(1'b0), .errorin_i(1'b0), .eventreq_i(1'b0),
        .bootfromrom_i(1'b0), .boot_en_i(1'b0),
        .boot_iptr_i(32'h80000070), .memory_init_hold_i(hold_init),
        .load_en_i(load), .load_widx_i(load_index), .load_data_i(load_data),
        .ext_mem_ready_i(1'b0), .ext_mem_rdata_i(32'd0),
        .trace_valid_o(trace), .trace_pc_o(pc), .trace_fn_o(fn),
        .trace_op_o(op), .trace_a_o(cpu_a),
        .fp_trace_valid_o(fp_issue), .fp_complete_valid_o(fp_complete),
        .fp_complete_pc_o(complete_pc), .fp_complete_op_o(complete_op),
        .fp_trace_fa_o(fa), .fp_trace_fb_o(fb), .fp_trace_fc_o(fc),
        .fp_trace_double_o(tags), .fp_trace_round_o(rounding),
        .fp_trace_error_o(fp_error), .errorpin_o(error_pin),
        .error_o(fatal_error), .halted_o(halted),
        .wr_valid_o(write_valid), .wr_addr_o(write_addr), .wr_data_o(write_data),
        .link0_in_d_i(8'd0), .link0_in_valid_i(1'b0), .link0_out_ack_i(1'b0),
        .link1_in_d_i(8'd0), .link1_in_valid_i(1'b0), .link1_out_ack_i(1'b0),
        .link2_in_d_i(8'd0), .link2_in_valid_i(1'b0), .link2_out_ack_i(1'b0),
        .link3_in_d_i(8'd0), .link3_in_valid_i(1'b0), .link3_out_ack_i(1'b0));

    task tick;
        begin #1; clk = 1; #1; clk = 0; #1; end
    endtask

    initial begin
        if (!$value$plusargs("image=%s", image_path) ||
            !$value$plusargs("precision=%d", precision) ||
            !$value$plusargs("divide_pc=%h", divide_pc) ||
            !$value$plusargs("marker_pc=%h", marker_pc) ||
            !$value$plusargs("readback_pc=%h", readback_pc) ||
            !$value$plusargs("fp_store_pc=%h", fp_store_pc) ||
            !$value$plusargs("test_fp_pc=%h", test_fp_pc) ||
            !$value$plusargs("test_cpu_pc=%h", test_cpu_pc))
            $fatal(1, "missing overlap fixture argument");
        expected = precision == 64 ? 64'h3fd5555555555555 : 64'h3eaaaaab;
        $readmemh(image_path, image);
        tick(); tick();
        for (i = 0; i < 1024; i = i+1) begin
            load = 1; load_index = 10'(i); load_data = image[i]; tick();
        end
        load = 0; rst = 0; hold_init = 0;
        for (cycles = 0; cycles < 20000; cycles = cycles+1) begin
            tick();
            if (fatal_error || error_pin) $fatal(1, "unexpected CPU Error during finite fixture");
            if (fp_issue && !trace) $fatal(1, "FP issue without CPU instruction");
            if (trace && pc == divide_pc) begin
                if (!fp_issue || pending || divisions_issued != 0)
                    $fatal(1, "division issue was missing or duplicated");
                pending = 1;
                divisions_issued = divisions_issued+1;
                saved_fa = fa; saved_fb = fb; saved_fc = fc; saved_tags = tags;
                if (fp_error || rounding != 0)
                    $fatal(1, "division fixture controls were not initialised");
            end else if (trace && pending && !fp_complete) begin
                if (fp_issue) $fatal(1, "following FP instruction issued while division pending");
                integer_commits = integer_commits+1;
                if (pc == marker_pc) begin
                    if (fn != 4'he || op != 0) $fatal(1, "marker did not commit STNL");
                    saw_marker = 1;
                end
            end
            if (pending && !fp_complete) begin
                if ({fa,fb,fc,tags} !== {saved_fa,saved_fb,saved_fc,saved_tags})
                    $fatal(1, "live FP state changed before numerical completion");
                if (fp_error) $fatal(1, "FP Error appeared before finite completion");
            end
            if (fp_complete && complete_pc == divide_pc) begin
                if (!pending || complete_op != 32'h8c || divisions_completed != 0)
                    $fatal(1, "division completion metadata/ownership wrong");
                if (integer_commits < 2 || !saw_marker)
                    $fatal(1, "integer CPU/store progress missing before division completion: %0d", integer_commits);
                if (fa !== expected || tags[0] !== (precision == 64) || fp_error || rounding != 0)
                    $fatal(1, "division result/tag/control wrong: %h", fa);
                pending = 0;
                divisions_completed = divisions_completed+1;
            end
            if (trace && pc == fp_store_pc) begin
                if (!fp_issue || pending || divisions_completed != 1)
                    $fatal(1, "FP store did not interlock with division completion");
                saw_store = 1;
            end
            if (trace && pc == readback_pc) begin
                if (cpu_a != 42) $fatal(1, "overlapped integer store/readback wrong");
                saw_readback = 1;
            end
            if (write_valid && write_addr == 32'h80000600) output_low = write_data;
            if (write_valid && write_addr == 32'h80000604) output_high = write_data;
            if (trace && pc == test_fp_pc) begin
                if (cpu_a != 1) $fatal(1, "finite arithmetic unexpectedly set FP_Error");
                saw_fp_test = 1;
            end
            if (trace && pc == test_cpu_pc) begin
                if (cpu_a != 1) $fatal(1, "finite arithmetic changed CPU Error");
                saw_cpu_test = 1;
            end
            if (halted) begin
                if (pending || divisions_issued != 1 || divisions_completed != 1 ||
                    !saw_store || !saw_readback || !saw_fp_test || !saw_cpu_test ||
                    output_low !== expected[31:0] ||
                    (precision == 64 && output_high !== expected[63:32]))
                    $fatal(1, "incomplete overlap fixture or wrong FP store");
                $display("FP overlap PASS precision=%0d integer_commits=%0d", precision, integer_commits);
                $finish;
            end
        end
        $fatal(1, "FP overlap fixture timed out");
    end
endmodule
