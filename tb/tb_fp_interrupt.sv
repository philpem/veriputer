// ACWG Figure 7.3 (printed p65): an interrupt during a blocked second
// division must wait for both divisions before high-priority FP activation.
// Only public load, EventReq/Ack/Waiting, CPU and FP observation ports used.
module tb_fp_interrupt;
    reg clk = 0, rst = 1, hold_init = 1, load = 0, event_req = 0;
    reg [10:0] load_index = 0;
    reg [31:0] load_data = 0;
    wire trace, fp_issue, fp_complete, fp_error, error_pin, fatal_error, halted;
    wire event_waiting, event_ack;
    wire [31:0] pc, op, complete_pc, complete_op, cpu_a, owner_wdesc, cpu_wptr;
    wire [3:0] fn;
    wire [63:0] fa, fb, fc;
    wire [2:0] tags;
    wire [1:0] rounding;
    wire write_valid;
    wire [31:0] write_addr, write_data;
    reg [31:0] image [0:2047];
    reg [31:0] first_pc, second_pc, high_pc, store_pc, test_pc;
    reg [63:0] expected_first, expected_second;
    reg [31:0] output_low = 0, output_high = 0;
    reg pending = 0, high_seen = 0, store_seen = 0, test_seen = 0, ack_seen = 0;
    integer precision, i, cycles, request_cycle = -1, issued = 0, completed = 0;
    string image_path;

    t425_top #(.INT_RAM_WORDS(2048), .INCLUDE_T800_OPS(1),
        .INCLUDE_T805_FPU(1), .SELF_TICK(0)) dut (
        .clk_i(clk), .rst_i(rst), .tick_i(1'b0),
        .analyse_i(1'b0), .errorin_i(1'b0), .eventreq_i(event_req),
        .bootfromrom_i(1'b0), .boot_en_i(1'b0),
        .boot_iptr_i(32'h80000070), .memory_init_hold_i(hold_init),
        .load_en_i(load), .load_widx_i(load_index), .load_data_i(load_data),
        .ext_mem_ready_i(1'b0), .ext_mem_rdata_i(32'd0),
        .trace_valid_o(trace), .trace_pc_o(pc), .trace_fn_o(fn),
        .trace_op_o(op), .trace_a_o(cpu_a), .trace_wptr_o(cpu_wptr),
        .fp_trace_valid_o(fp_issue), .fp_complete_valid_o(fp_complete),
        .fp_complete_pc_o(complete_pc), .fp_complete_op_o(complete_op),
        .fp_trace_fa_o(fa), .fp_trace_fb_o(fb), .fp_trace_fc_o(fc),
        .fp_trace_double_o(tags), .fp_trace_round_o(rounding),
        .fp_trace_error_o(fp_error), .fp_trace_wdesc_o(owner_wdesc), .errorpin_o(error_pin),
        .error_o(fatal_error), .halted_o(halted),
        .eventwaiting_o(event_waiting), .eventack_o(event_ack),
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
            !$value$plusargs("first_pc=%h", first_pc) ||
            !$value$plusargs("second_pc=%h", second_pc) ||
            !$value$plusargs("high_pc=%h", high_pc) ||
            !$value$plusargs("store_pc=%h", store_pc) ||
            !$value$plusargs("test_pc=%h", test_pc))
            $fatal(1, "missing interrupt fixture argument");
        expected_first = precision == 64 ? 64'h3fd5555555555555 : 64'h3eaaaaab;
        expected_second = precision == 64 ? 64'h4018000000000000 : 64'h40c00000;
        $readmemh(image_path, image);
        tick(); tick();
        for (i = 0; i < 2048; i = i+1) begin
            load = 1; load_index = 11'(i); load_data = image[i]; tick();
        end
        load = 0; rst = 0; hold_init = 0;
        for (cycles = 0; cycles < 40000; cycles = cycles+1) begin
            tick();
            if (fatal_error || error_pin) $fatal(1, "unexpected CPU error");
            if (cycles == request_cycle) begin
                if (!event_waiting || !pending || issued != 1 || completed != 0)
                    $fatal(1, "EventReq did not land during first divide/blocked successor");
                event_req = 1;
            end
            if (event_ack) ack_seen = 1;
            if (trace && (pc == first_pc || pc == second_pc)) begin
                if (!fp_issue || pending || owner_wdesc != 32'h80001001)
                    $fatal(1, "division issue lost, overlapped, or has wrong owner");
                if (pc == first_pc) begin
                    if (issued != 0) $fatal(1, "duplicate first division");
                    request_cycle = cycles+12;
                end else if (issued != 1 || completed != 1 || !event_req || high_seen)
                    $fatal(1, "second division interrupted before it could issue");
                issued = issued+1;
                pending = 1;
            end
            if (fp_complete && (complete_pc == first_pc || complete_pc == second_pc)) begin
                if (!pending || complete_op != 32'h8c || owner_wdesc != 32'h80001001 ||
                    completed != issued-1 || !fp_error || rounding != 0)
                    $fatal(1, "division completion ownership/control wrong");
                if (fa !== (completed == 0 ? expected_first : expected_second) ||
                    tags[0] !== (precision == 64))
                    $fatal(1, "division result wrong: %h", fa);
                completed = completed+1;
                pending = 0;
            end
            if (trace && event_req && cpu_wptr == 32'h80000c00) begin
                if (completed != 2 || pending)
                    $fatal(1, "high priority ran before both divisions finished");
                if (pc == high_pc) high_seen = 1;
            end
            if (trace && pc == store_pc) begin
                if (!high_seen || completed != 2 || owner_wdesc != 32'h80001001)
                    $fatal(1, "low FP store did not resume after high clobber");
                store_seen = 1;
            end
            if (write_valid && write_addr == 32'h80000600) output_low = write_data;
            if (write_valid && write_addr == 32'h80000604) output_high = write_data;
            if (trace && pc == test_pc) begin
                if (!store_seen || cpu_a != 0)
                    $fatal(1, "low FP_Error lost across high clear/aux restore");
                test_seen = 1;
            end
            if (halted) begin
                if (pending || issued != 2 || completed != 2 || !high_seen || !ack_seen ||
                    !store_seen || !test_seen || output_low !== expected_second[31:0] ||
                    (precision == 64 && output_high !== expected_second[63:32]))
                    $fatal(1, "incomplete interrupt fixture or low bank not restored");
                $display("FP interrupt PASS precision=%0d", precision);
                $finish;
            end
        end
        $fatal(1, "FP interrupt fixture timed out");
    end
endmodule
