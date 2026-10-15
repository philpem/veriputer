// Public-port lifecycle checks: Analyse drains an issued division; physical
// reset cancels it while retaining architectural FP registers and tags.
module tb_fp_lifecycle;
    reg clk = 0, rst = 1, hold_init = 1, load = 0, analyse = 0;
    reg [9:0] load_index = 0;
    reg [31:0] load_data = 0;
    wire trace, fp_issue, fp_complete, fp_error, error_pin, fatal_error, halted;
    wire [31:0] pc, op, complete_pc, complete_op, cpu_a, owner_wdesc;
    wire [3:0] fn;
    wire [63:0] fa, fb, fc;
    wire [2:0] tags;
    wire [1:0] rounding;
    wire write_valid;
    wire [31:0] write_addr, write_data;
    reg [31:0] image [0:1023];
    reg [31:0] divide_pc, stop_pc, saved_owner;
    reg [63:0] expected, saved_fa, saved_fb, saved_fc;
    reg [2:0] saved_tags;
    reg pending = 0, reset_done = 0, saw_halt = 0, saw_stop = 0;
    integer precision, scenario, i, cycles, wait_cycles;
    integer divisions_issued = 0, divisions_completed = 0, halt_cycle = -1;
    string image_path;

    t425_top #(.INT_RAM_WORDS(1024), .INCLUDE_T800_OPS(1),
        .INCLUDE_T805_FPU(1), .SELF_TICK(0)) dut (
        .clk_i(clk), .rst_i(rst), .tick_i(1'b0),
        .analyse_i(analyse), .errorin_i(1'b0), .eventreq_i(1'b0),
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
        .fp_trace_error_o(fp_error), .fp_trace_wdesc_o(owner_wdesc), .errorpin_o(error_pin),
        .error_o(fatal_error), .halted_o(halted),
        .wr_valid_o(write_valid), .wr_addr_o(write_addr), .wr_data_o(write_data),
        .link0_in_d_i(8'd0), .link0_in_valid_i(1'b0), .link0_out_ack_i(1'b0),
        .link1_in_d_i(8'd0), .link1_in_valid_i(1'b0), .link1_out_ack_i(1'b0),
        .link2_in_d_i(8'd0), .link2_in_valid_i(1'b0), .link2_out_ack_i(1'b0),
        .link3_in_d_i(8'd0), .link3_in_valid_i(1'b0), .link3_out_ack_i(1'b0));

    task tick;
        begin #1; clk = 1; #1; clk = 0; #1; end
    endtask

    task unchanged_fp;
        begin
            if ({fa,fb,fc,tags} !== {saved_fa,saved_fb,saved_fc,saved_tags} ||
                fp_error || rounding != 0)
                $fatal(1, "architectural FP bank changed without completion");
        end
    endtask

    initial begin
        if (!$value$plusargs("image=%s", image_path) ||
            !$value$plusargs("precision=%d", precision) ||
            !$value$plusargs("scenario=%d", scenario) ||
            !$value$plusargs("divide_pc=%h", divide_pc) ||
            !$value$plusargs("stop_pc=%h", stop_pc))
            $fatal(1, "missing lifecycle fixture argument");
        expected = precision == 64 ? 64'h3fd5555555555555 : 64'h3eaaaaab;
        $readmemh(image_path, image);
        tick(); tick();
        for (i = 0; i < 1024; i = i+1) begin
            load = 1; load_index = 10'(i); load_data = image[i]; tick();
        end
        load = 0; rst = 0; hold_init = 0;
        for (cycles = 0; cycles < 30000; cycles = cycles+1) begin
            tick();
            if (fatal_error || error_pin) $fatal(1, "unexpected CPU error");
            if (saw_halt && trace) $fatal(1, "CPU committed after Analyse halt");
            if (trace && pc == divide_pc) begin
                if (!fp_issue || pending) $fatal(1, "missing/overlapping division issue");
                divisions_issued = divisions_issued+1;
                saved_fa = fa; saved_fb = fb; saved_fc = fc; saved_tags = tags;
                saved_owner = owner_wdesc;
                if (fp_error || rounding != 0) $fatal(1, "reinitialisation controls wrong");
                if (scenario == 1 && !reset_done) begin
                    // Reset before the 109-step quotient can complete. Hold
                    // CPU fetch after release to distinguish cancellation
                    // from an old operation completing during bootstrap.
                    rst = 1; hold_init = 1;
                    tick(); tick();
                    if (fp_complete || trace) $fatal(1, "reset emitted stale completion/commit");
                    unchanged_fp();
                    rst = 0;
                    for (wait_cycles = 0; wait_cycles < 250; wait_cycles = wait_cycles+1) begin
                        tick();
                        if (fp_complete || trace) $fatal(1, "cancelled division completed after reset");
                        unchanged_fp();
                    end
                    reset_done = 1;
                    hold_init = 0;
                end else begin
                    pending = 1;
                    analyse = 1;
                end
            end
            if (trace && pc == stop_pc) begin
                if (!pending) $fatal(1, "STOPP unexpectedly overtook division setup");
                saw_stop = 1;
            end
            if (pending && !fp_complete) unchanged_fp();
            if (halted && !saw_halt) begin
                if (!pending || !saw_stop || divisions_completed != 0)
                    $fatal(1, "Analyse did not halt before division completed");
                saw_halt = 1;
                halt_cycle = cycles;
            end
            if (fp_complete && complete_pc == divide_pc) begin
                if (!pending || !saw_halt || complete_op != 32'h8c || divisions_completed ||
                    owner_wdesc != saved_owner)
                    $fatal(1, "division completion lifecycle/ownership wrong");
                if (fa !== expected || tags[0] !== (precision == 64) || fp_error || rounding != 0)
                    $fatal(1, "post-halt division result/control wrong: %h", fa);
                pending = 0;
                divisions_completed = divisions_completed+1;
            end
            if (saw_halt && !pending && cycles-halt_cycle > 250) begin
                if (divisions_completed != 1 ||
                    divisions_issued != (scenario == 1 ? 2 : 1))
                    $fatal(1, "missing/duplicate division lifecycle");
                $display("FP lifecycle PASS precision=%0d scenario=%0d", precision, scenario);
                $finish;
            end
        end
        $fatal(1, "FP lifecycle timed out");
    end
endmodule
