// Real-clock timer walk interruption using t425_top's ordinary mem_core.
// Memory and process descriptors are seeded while reset is asserted. The
// running low process and preempting high handler then execute normal code.
module scheduler_resume_timing;
    reg clk = 0;
    reg rst = 1;
    reg tick = 0;
    reg analyse = 0;
    reg eventreq = 0;
    integer n;
    integer cycles;
    integer checkpoints;
    integer sched_accepted = -1;
    integer resume_read = -1;
    integer sched_commits = 0;
    integer analyse_pulse_cycle = -1;
    reg endp_mode;
    reg [31:0] sched_pc, sched_next, sched_a, sched_b, sched_c;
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
        .ACCURATE_INSTRUCTION_TIMING(1),
        .ENTRY_WPTR(32'h80000f00)
    ) dut (
        .memory_init_hold_i(1'b0),
        .clk_i(clk),
        .rst_i(rst),
        .tick_i(tick),
        .analyse_i(analyse),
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
                32'h80000d00 ||
                !dut.core.ten0_r ||
                dut.core.tnext0_r != 1500)
                $fatal(1, "high timer queue changes lost on low restore");
        end
    endtask

    initial begin
        deleting = $test$plusargs("delete");
        endp_mode = $test$plusargs("endp");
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
        // High DIST is nonblocking after timer fire and changes its own
        // queue when awakened by Event. It still clobbers the live A/B/C and
        // timer scratch state before its STOPP/ENDP restores the genuine bank.
        if (redirect && endp_mode) begin
            put(32'h80000200, 32'h20202067);
            put(32'h80000204, 32'h42202320);
            put(32'h80000208, 32'h20202067);
            put(32'h8000020c, 32'h40232020);
            put(32'h80000210, 32'h404140e0);
            put(32'h80000214, 32'h4526fe22);
            put(32'h80000218, 32'h20202067);
            put(32'h8000021c, 32'h40202620);
            put(32'h80000220, 32'h000000f3);
        end else if (redirect) begin
            put(32'h80000200, 32'h20202067);
            put(32'h80000204, 32'h42202320);
            put(32'h80000208, 32'h20202067);
            put(32'h8000020c, 32'h40232020);
            put(32'h80000210, 32'h404140e0);
            put(32'h80000214, 32'h4526fe22);
            put(32'h80000218, 32'h0000f521);
        end else if (endp_mode) begin
            put(32'h80000200, 32'h22404140);
            put(32'h80000204, 32'h674526fe);
            put(32'h80000208, 32'h20202020);
            put(32'h8000020c, 32'hf3402026);
        end else begin
            put(32'h80000200, 32'h22404140);
            put(32'h80000204, 32'h214526fe);
            put(32'h80000208, 32'h000000f5);
        end
        put(32'h80000600, 32'h80000200);
        put(32'h80000604, 32'd2);
        if (redirect) begin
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
        put(32'h80000e00 - 16, event_mode ? 32'h80000000 : 32'h80000d00);
        put(32'h80000e00 - 20, 2000);
        put(32'h80000d00 - 16, event_mode ? 32'h80000e00 : 32'h80000000);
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
            if (dut.core.state == 1 && dut.core.body_en && dut.core.dec_op_ok &&
                dut.core.wdesc == 32'h80000e00 && dut.core.dfn == 4'hf &&
                dut.core.op_now == (endp_mode ? 32'h3 : 32'h15)) begin
                if (sched_accepted >= 0) $fatal(1, "terminating opcode accepted twice");
                sched_accepted = cycles;
                sched_pc = dut.core.insn_first ? dut.core.pc_now : dut.core.insn_pc;
                sched_next = dut.core.next_now;
                sched_a = dut.core.areg; sched_b = dut.core.breg; sched_c = dut.core.creg;
            end
            if (sched_accepted >= 0 && resume_read < 0 &&
                dut.core.wdesc == 32'h80000f01 && dut.cpu_ram_re &&
                dut.cpu_ram_addr == 32'h80000730) begin
                resume_read = cycles;
                if (cycles - sched_accepted !=
                    ((deleting ? 19 : 20) + (endp_mode ? 1 : 0)))
                    $fatal(1, "resume request edge delta=%0d", cycles - sched_accepted);
                if (!dut.core.timer_live_r || dut.core.timer_saved_r ||
                    dut.core.insn_pc != low_pc ||
                    dut.core.exe_op != (deleting ? 32'h2e : 32'h2b))
                    $fatal(1, "restored instruction identity lost");
            end
            if (dut.core.state == 126 && $test$plusargs("checkpoint-reset")) begin
                rst = 1;
                step;
                if (dut.core.sched_live_r || dut.core.sched_resume_r ||
                    dut.core.sched_move_entry_r || dut.core.timer_live_r ||
                    dut.core.timer_saved_r || dut.trace_valid_o || dut.wr_valid_o)
                    $fatal(1, "checkpoint reset retained continuation");
                $display("PASS checkpoint reset clears private and scheduler continuation");
                $finish;
            end
            // Pulse for one edge only; the deferred opcode must retain it
            // even if the checkpoint pad has not reached its exit yet.
            if (dut.core.state == 126 && $test$plusargs("checkpoint-analyse") &&
                analyse_pulse_cycle < 0) begin
                analyse = 1;
                analyse_pulse_cycle = cycles;
            end else if (analyse_pulse_cycle >= 0) begin
                analyse = 0;
            end
            step;
            if ($test$plusargs("checkpoint-analyse") && analyse_pulse_cycle >= 0 &&
                dut.core.state == 16) begin
                if (!dut.trace_valid_o || dut.trace_pc_o != sched_pc ||
                    dut.trace_wptr_o != 32'h80000e00 || resume_read >= 0)
                    $fatal(1, "checkpoint Analyse lost original END trace");
                $display("PASS checkpoint Analyse preserves END trace before resume read");
                $finish;
            end
            if (dut.trace_valid_o && sched_accepted >= 0 &&
                dut.trace_pc_o == sched_pc && dut.trace_wptr_o == 32'h80000e00) begin
                sched_commits = sched_commits + 1;
                if (dut.trace_op_o != (endp_mode ? 32'h3 : 32'h15) ||
                    dut.trace_a_o != sched_a || dut.trace_b_o != sched_b ||
                    dut.trace_c_o != sched_c)
                    $fatal(1, "STOP/END trace payload changed during restore");
            end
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
        if (resume_read < 0 || sched_commits != 1) $fatal(1, "missing checkpoint accepted=%0d read=%0d schedCommits=%0d",sched_accepted,resume_read,sched_commits);
        if (!done || low_commits != 1 || high_commits < 2 ||
            checkpoints < 16 || low_writes != (deleting ? 2 : 5))
            $fatal(1, "fixture timeout/delete=%0d event=%0d state=%0d checkpoints=%0d low=%0d high=%0d",
                   deleting, event_mode, dut.core.state, checkpoints,
                   low_commits, high_commits);
        $display("CHECKPOINT kind=%s opcode=%s accepted=%0d firstLinkRead=%0d inclusive=%0d oneSchedCommit preservedContext",
                 deleting ? "TimeDel" : "TimeIns", endp_mode ? "ENDP" : "STOPP",
                 sched_accepted, resume_read, resume_read - sched_accepted + 1);
        $display("PASS end-to-end deleting=%0d event=%0d cycles=%0d checkpoints=%0d high=%0d one low commit pc=%h successor=%h",
                 deleting, event_mode, cycles, checkpoints, high_commits,
                 low_pc, low_next);
        $finish;
    end
endmodule
