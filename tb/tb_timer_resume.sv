// Real-clock timer walk interruption using t425_top's ordinary mem_core.
// Memory and process descriptors are seeded while reset is asserted. The
// running low process and preempting high handler then execute normal code.
module timer_resume_e2e;
    reg clk = 0;
    reg rst = 1;
    reg tick = 0;
    reg eventreq = 0;
    integer n;
    integer cycles;
    integer checkpoints;
    integer low_commits;
    integer high_commits;
    integer low_writes;
    reg deleting;
    reg redirect;
    reg event_mode;
    reg injected;
    reg high_seen;
    reg done;
    reg [31:0] low_pc;
    reg [31:0] low_next;

    always #5 clk = ~clk;

    t425_top #(
        .SELF_TICK(0),
        .ENTRY_WPTR(32'h80000f00)
    ) dut (
        .memory_init_hold_i(1'b0),
        .clk_i(clk),
        .rst_i(rst),
        .tick_i(tick),
        .analyse_i(1'b0),
        .errorin_i(1'b0),
        .eventreq_i(eventreq),
        .boot_iptr_i(32'h80000070),
        .boot_en_i(1'b0),
        .bootfromrom_i(1'b0),
        .load_en_i(1'b0),
        .load_widx_i(10'b0),
        .load_data_i(32'b0),
        .link0_out_ack_i(1'b0),
        .link0_in_d_i(8'b0),
        .link0_in_valid_i(1'b0),
        .link1_out_ack_i(1'b0),
        .link1_in_d_i(8'b0),
        .link1_in_valid_i(1'b0),
        .link2_out_ack_i(1'b0),
        .link2_in_d_i(8'b0),
        .link2_in_valid_i(1'b0),
        .link3_out_ack_i(1'b0),
        .link3_in_d_i(8'b0),
        .link3_in_valid_i(1'b0)
    );

    task step;
        begin
            @(posedge clk);
            #1;
        end
    endtask

    task put(input [31:0] addr, input [31:0] value);
        begin
            dut.bram.mem[(addr & 32'hfff) >> 2] = value;
        end
    endtask

    function [31:0] get(input [31:0] addr);
        get = dut.bram.mem[(addr & 32'hfff) >> 2];
    endfunction

    task check_saved_context;
        begin
            // t414b.occ SaveRegisters: Wdesc, successor Iptr, A/B/C, Status.
            // The third failed test examined node #740 through #720.TLink.
            if (dut.core.core_bank.r[3] != 32'h80000f01 ||
                dut.core.core_bank.r[4] != low_next ||
                dut.core.core_bank.r[6] != 32'h80000710 ||
                dut.core.core_bank.r[7] != 32'h80000740 ||
                dut.core.core_bank.r[8][5:4] != (deleting ? 2'b01 : 2'b10))
                $fatal(1, "reference SaveBase context");
            if (dut.core.core_bank.r[5] != (deleting ? 0 : 2001))
                $fatal(1, "timer instruction A saved");
        end
    endtask

    task check_low_write;
        begin
            if (deleting) begin
                if ((low_writes == 0 && dut.wr_addr_o != 32'h800008d0) ||
                    (low_writes == 1 && dut.wr_addr_o != 32'h80000ef0) ||
                    low_writes > 1)
                    $fatal(1, "delete final write order");
            end else begin
                case (low_writes)
                    0: if (dut.wr_addr_o != 32'h80000ef4 ||
                           dut.wr_data_o != 32'h80000002)
                        $fatal(1, "insert State write");
                    1: if (dut.wr_addr_o != 32'h80000eec ||
                           dut.wr_data_o != 2001)
                        $fatal(1, "insert Time write");
                    2: if (dut.wr_addr_o != 32'h800008d0 || !high_seen)
                        $fatal(1, "insert predecessor before high handler");
                    3: if (dut.wr_addr_o != 32'h80000ef0)
                        $fatal(1, "insert TLink write");
                    4: if (dut.wr_addr_o != 32'h80000efc)
                        $fatal(1, "insert Iptr write");
                    default: $fatal(1, "duplicated insertion writes");
                endcase
            end
            low_writes = low_writes + 1;
        end
    endtask

    task check_low_completion;
        begin
            if (!high_seen || dut.trace_op_o != (deleting ? 32'h2e : 32'h2b))
                $fatal(1, "low commit context or interrupt order");
            if (dut.core.status_reg[5:4] != 0 ||
                dut.core.timer_live_r || dut.core.timer_saved_r)
                $fatal(1, "timer flags/context not cleared");
            if (dut.core.exe_next != (redirect ? 32'h80000302 : low_next))
                $fatal(1, "lost public successor PC");
            if (!dut.core.ten1_r || dut.core.tnext1_r != 1000)
                $fatal(1, "low head not rearmed");
            if (get(32'h800008e0 - 16) !=
                (deleting ? 32'h80000000 : 32'h80000f00))
                $fatal(1, "low predecessor corrupted");
            if (get(32'h80000f00 - 16) !=
                (deleting ? 32'h80000002 : 32'h80000000))
                $fatal(1, "low TLink incorrect");
            if (!deleting && get(32'h80000f00 - 4) !=
                (redirect ? 32'h80000302 : low_next))
                $fatal(1, "workspace public successor incorrect");
            if (event_mode && get(32'h80000d00 - 16) != 32'h80000000)
                $fatal(1, "high dist did not unlink its own node");
            if (dut.core.core_bank.r[1] !=
                (event_mode ? 32'h80000d00 : 32'h80000e00) ||
                !dut.core.ten0_r ||
                dut.core.tnext0_r != (event_mode ? 1500 : 2001))
                $fatal(1, "high timer queue changes lost on low restore");
        end
    endtask

    initial begin
        deleting = $test$plusargs("delete");
        redirect = $test$plusargs("redirect");
        event_mode = $test$plusargs("event");
        checkpoints = 0;
        low_writes = 0;
        low_commits = 0;
        high_commits = 0;
        injected = 0;
        high_seen = 0;
        done = 0;
        step;
        step;
        @(negedge clk);

        // Assembled with tools/tpasm.py. Both low programs end ldc 77; stopp.
        if (deleting) begin
            // ldc 0; ldc 1; ldc 1; dist (nonzero original guard A)
            put(32'h80000070, 32'h22414140);
            put(32'h80000074, 32'h214d24fe);
            put(32'h80000078, 32'h000000f5);
        end else begin
            // ldc 2000; tin
            put(32'h80000070, 32'h22402d27);
            put(32'h80000074, 32'h214d24fb);
            put(32'h80000078, 32'h000000f5);
        end
        if (event_mode) begin
            // ldc 0; ldc 1; ldc 0; dist; ldc 101; stopp
            put(32'h80000200, 32'h22404140);
            put(32'h80000204, 32'h214526fe);
            put(32'h80000208, 32'h000000f5);
        end else begin
            // ldc 2000; tin; ldc 101; stopp
            put(32'h80000200, 32'h22402d27);
            put(32'h80000204, 32'h214526fb);
            put(32'h80000208, 32'h000000f5);
        end

        if (redirect) begin
            // High code first stores #80000302 into public SaveBase.Iptr
            // (#80000030), then performs its usual scratch-clobbering timer op.
            put(32'h80000200, 32'h20202067);
            put(32'h80000204, 32'h42202320);
            put(32'h80000208, 32'h20202067);
            put(32'h8000020c, 32'h40232020);
            if (event_mode) begin
                put(32'h80000210, 32'h404140e0);
                put(32'h80000214, 32'h4526fe22);
            end else begin
                put(32'h80000210, 32'h402d27e0);
                put(32'h80000214, 32'h4526fb22);
            end
            put(32'h80000218, 32'h0000f521);
            // Distinct redirected continuation: ldc 909; stopp at #302.
            // Its prefixes cross a word boundary. The preceding two rev
            // bytes are traps for an incorrect fetch that restarts at #300.
            put(32'h80000300, 32'h2823f0f0);
            put(32'h80000304, 32'h00f5214d);
        end

        // Sixteen low nodes; deletion also links the running low process.
        dut.core.core_bank.r[2] = 32'h80000700; // TimerBase[1] (#28)
        dut.core.core_bank.r[1] = event_mode ? 32'h80000d00 : 32'h80000e00;
        dut.core.core_bank.r[0] = 32'h80000e00; // high event process descriptor
        for (n = 0; n < 16; n = n + 1) begin
            put(32'h80000700 + n * 32, 100 + n);
            put(32'h80000700 + n * 32 - 20, 1000 + n);
            put(32'h80000700 + n * 32 - 12, 32'h80000003);
            put(32'h80000700 + n * 32 - 16,
                (n == 15) ? (deleting ? 32'h80000f00 : 32'h80000000) :
                            (32'h80000720 + n * 32));
        end
        put(32'h80000f00 - 16, 32'h80000000);
        put(32'h80000f00 - 20, 1100);
        put(32'h80000e00 - 4, 32'h80000200);
        put(32'h80000e00 - 12, 32'h80000002);
        put(32'h80000e00 - 16, 32'h80000000);
        put(32'h80000e00 - 20, 2000);
        put(32'h80000d00 - 16, 32'h80000e00);
        put(32'h80000d00 - 20, 1500);
        put(32'h80000d00 - 12, 32'h80000003);
        rst = 0;

        // Only setup changes timer controls. Execution and every memory
        // response below use the ordinary core sequencer and mem_core.
        dut.core.ten1_r = 1;
        dut.core.tnext1_r = 1000;
        dut.core.ten0_r = 0;
        for (cycles = 0; cycles < 20000 && !done; cycles = cycles + 1) begin
            tick = 1;
            if (dut.core.state == 123 && dut.core.wdesc == 32'h80000f01) begin
                checkpoints = checkpoints + 1;
                if (checkpoints == 3 && !injected) begin
                    low_pc = dut.core.insn_pc;
                    low_next = dut.core.exe_next;
                    if (event_mode) begin
                        dut.core.event_waiting_r = 1;
                        dut.core.event_pri_r = 0;
                        dut.core.event_arm_r = 1;
                        eventreq = 1;
                    end else begin
                        dut.core.ten0_r = 1;
                        dut.core.tnext0_r = dut.core.clk0_r + 1;
                    end
                    injected = 1;
                end
            end
            step;
            if (dut.wr_valid_o &&
                (dut.wr_addr_o == 32'h80000ef4 ||
                 dut.wr_addr_o == 32'h80000eec ||
                 dut.wr_addr_o == 32'h800008d0 ||
                 dut.wr_addr_o == 32'h80000ef0 ||
                 dut.wr_addr_o == 32'h80000efc))
                check_low_write;
            if (dut.trace_valid_o) begin
                if (dut.trace_wptr_o == 32'h80000e00) begin
                    if (!high_seen)
                        check_saved_context;
                    high_seen = 1;
                    high_commits = high_commits + 1;
                    if ($test$plusargs("reset")) begin
                        // A real low timer context is suspended at this point.
                        if (!dut.core.timer_saved_r)
                            $fatal(1, "reset fixture has no suspended context");
                        @(negedge clk);
                        rst = 1;
                        step;
                        if (dut.core.timer_saved_r || dut.core.timer_live_r ||
                            dut.core.status_reg[5:4] != 0)
                            $fatal(1, "reset retained suspended timer context");
                        // Reboot through a simple normal program. A stale
                        // continuation must not resume the interrupted timer.
                        @(negedge clk);
                        put(32'h80000070, 32'h21f54a24); // ldc 74; stopp
                        rst = 0;
                        repeat (20) begin
                            step;
                            if (dut.core.state == 123 || dut.core.state == 124 ||
                                dut.core.timer_live_r || dut.core.timer_saved_r)
                                $fatal(1, "stale timer continuation after reset");
                            @(negedge clk);
                        end
                        $display("PASS end-to-end reset invalidates suspended timer context");
                        $finish;
                    end
                end
                if (dut.trace_wptr_o == 32'h80000f00 && dut.trace_pc_o == low_pc) begin
                    low_commits = low_commits + 1;
                    check_low_completion;
                    done = !(redirect && deleting);
                end
                if (redirect && deleting && low_commits > 0 &&
                    dut.trace_wptr_o == 32'h80000f00 &&
                    dut.trace_pc_o != low_pc) begin
                    if (dut.trace_pc_o != 32'h80000302 ||
                        dut.trace_fn_o != 4'h4 || dut.trace_a_o != 909)
                        $fatal(1, "deletion did not execute edited successor");
                    done = 1;
                end
            end
            @(negedge clk);
        end
        if (!done || low_commits != 1 || high_commits < 2 ||
            checkpoints < 16 || low_writes != (deleting ? 2 : 5))
            $fatal(1, "fixture timeout/delete=%0d event=%0d state=%0d checkpoints=%0d low=%0d high=%0d",
                   deleting, event_mode, dut.core.state, checkpoints,
                   low_commits, high_commits);
        $display("PASS end-to-end deleting=%0d event=%0d cycles=%0d checkpoints=%0d high=%0d one low commit pc=%h successor=%h",
                 deleting, event_mode, cycles, checkpoints, high_commits,
                 low_pc, low_next);
        $finish;
    end
endmodule
