// Independent observable timelines from T425 section 5.4, figure 5.9.
// k=0 begins T1 on processor rise; odd k denotes processor fall.
module wait_case #(parameter integer CASE = 0, EARLY = 0, T4_OVERRIDE = 0, T5 = 1, T6 = 1)(output reg done = 0);
    localparam integer T1 = CASE == 0 ? 2 : 1;
    localparam integer T2 = CASE == 2 ? 2 : 1;
    localparam integer T3 = 1;
    localparam integer T4 = T4_OVERRIDE != 0 ? T4_OVERRIDE : CASE == 0 ? 1 : 2;
    localparam integer B2 = T1;
    localparam integer B3 = B2 + T2;
    localparam integer B4 = B3 + T3;
    localparam integer NOMINAL = B4 + T4;
    reg clk = 0, rst = 1, req = 0, wr = 0, mem_wait = 0;
    reg [3:0] be = 0;
    reg [31:0] pad_in = 0;
    wire ready, busy, not_rd;
    wire [31:0] rdata, pad_out;
    wire [3:0] oe, not_wrb;
    wire [4:0] not_s;
    integer slot, mask, transfers = 0;
    integer ticks = 0, last_start = -1;
    reg previous_busy = 0;
    mem_t425bus #(.T1_TM(T1), .T2_TM(T2), .T3_TM(T3), .T4_TM(T4),
                  .T5_TM(T5), .T6_TM(T6), .EARLY_WRITE(EARLY),
                  .S1_TM(2), .S2_DELAY_TM(2), .S3_DELAY_TM(30),
                  .S4_DELAY_TM(18)) dut (
        .config_load_i(1'b0), .config_fields_i(47'b0),
        .manual_refresh_req_i(1'b0), .manual_refresh_dummy_i(1'b0),
        .manual_refresh_count_i(4'd1), .periodic_enable_i(1'b0),
        .config_ready_o(), .config_loaded_o(), .config_error_o(),
        .refresh_done_o(), .manual_refresh_error_o(),
        .dma_req_i(1'b0), .dma_enable_i(1'b0), .dma_granted_o(), .dma_pending_o(),
        .clk_i(clk), .rst_i(rst), .req_i(req), .wr_i(wr),
        .clockin_tick_i(1'b0),.not_mem_rf_o(),.refresh_pending_o(),.mem_wait_i(mem_wait), .addr_i(32'h1000), .wbe_i(be),
        .wdata_i(32'h76543210), .ready_o(ready), .rdata_o(rdata),
        .pad_data_i(pad_in), .pad_data_o(pad_out), .pad_oe_o(oe),
        .not_mem_rd_o(not_rd), .not_mem_wrb_o(not_wrb),
        .not_mem_s_o(not_s), .busy_o(busy)
    );
    task tick;
        begin
            ticks = ticks + 1;
            #1; clk = 1;
            #1; clk = 0;
            #1;
            if (rst) begin
                last_start = -1;
                previous_busy = 0;
            end else begin
                if (busy && !previous_busy) begin
                    if (last_start >= 0 && (ticks - last_start) % 2 != 0)
                        $fatal(1, "next T1 lost processor rising phase");
                    last_start = ticks;
                end
                previous_busy = busy;
            end
        end
    endtask

    // Mode 0: no wait (including legal odd T5); 1: figure panel;
    // mode 2: wait past counter wrap; 3: high pulse outside falling aperture.
    function wait_pin(input integer k, input integer mode);
        begin
            wait_pin = 0;
            if (mode == 1) begin
                if (CASE == 0) wait_pin = k < 5;
                else if (CASE == 1) wait_pin = k < 7;
                else wait_pin = k < 9;
            end else if (mode == 2) wait_pin = k < 89;
            else if (mode == 3) wait_pin = k == NOMINAL - 3;
            else if (mode == 4) wait_pin = k == NOMINAL;
        end
    endfunction

    task run_transfer(input integer mode, input integer write_access,
                      input [3:0] byte_mask);
        integer t5, end_t5, total, timeout, n;
        reg [3:0] expected_oe, expected_wrb;
        reg expected_rd;
        begin
            if (mode == 1) t5 = CASE == 0 ? 6 : CASE == 1 ? 8 : 10;
            else if (mode == 2) t5 = 90;
            else t5 = NOMINAL;
            end_t5 = t5 + T5;
            total = end_t5 + T6;
            if (total % 2) total = total + 1;
            req = 0; tick(); tick();
            req = 1; wr = write_access; be = byte_mask;
            mem_wait = wait_pin(0, mode);
            pad_in = 32'haaaaaaaa;
            timeout = 0;
            while (!busy && timeout < 10) begin tick(); timeout = timeout + 1; end
            if (!busy) $fatal(1, "request did not start");
            for (slot = 0; slot < total; slot = slot + 1) begin
                expected_rd = !(slot >= B4 && slot < end_t5 && !write_access);
                expected_wrb = (write_access && slot >= (EARLY ? B3 : B4) && slot < end_t5)
                    ? ~byte_mask : 4'hf;
                expected_oe = slot < B3 ? 4'hf : write_access ? byte_mask : 0;
                if (!busy || ready || not_rd !== expected_rd || not_wrb !== expected_wrb ||
                    oe !== expected_oe || not_s[0] !== !(slot >= B2 && slot < end_t5) ||
                    not_s[1] !== !(slot >= B2 && slot < B2 + 2) ||
                    not_s[2] !== !(slot >= B2 + 2 && slot < end_t5) ||
                    not_s[3] !== !(slot >= B2 + 30 && slot < end_t5) ||
                    not_s[4] !== !(slot >= B2 + 18 && slot < end_t5))
                    $fatal(1, "case%0d early%0d mode%0d slot%0d pin mismatch", CASE, EARLY, mode, slot);
                if (slot >= B3 && write_access && pad_out !== 32'h76543210)
                    $fatal(1, "write data changed during wait/hold");
                if (mode == 2 && slot == 70 && (!not_s[1] || not_s[0] || not_s[2]))
                    $fatal(1, "long wait strobes did not expire/stretch independently");
                // Change data after nominal T5, then immediately after final T5.
                if (mode == 1 || mode == 2) begin
                    if (slot >= NOMINAL) pad_in = 32'hbbbbbbbb;
                    if (slot >= end_t5) pad_in = 32'hcccccccc;
                end
                mem_wait = wait_pin(slot + 1, mode);
                tick();
            end
            if (busy || !ready) $fatal(1, "wrong actual completion boundary");
            if (!write_access && rdata !== ((mode == 1 || mode == 2)
                                          ? 32'hbbbbbbbb : 32'haaaaaaaa))
                $fatal(1, "read was not captured at final T5");
            transfers = transfers + 1;
            for (n = 0; n < 6; n = n + 1) begin
                tick();
                if (busy || ready) $fatal(1, "held-high request replayed");
            end
            req = 0; tick();
        end
    endtask

    initial begin
        tick(); tick(); rst = 0;
        run_transfer(0, 0, 0);
        if (T4_OVERRIDE == 0) run_transfer(1, 0, 0);
        run_transfer(2, 0, 0);
        // A rising-boundary pulse cannot replace the eligible falling sample.
        if (NOMINAL % 2 == 1) run_transfer(3, 0, 0);
        // A high first presented at nominal T4 end cannot insert a wait.
        run_transfer(4, 0, 0);
        for (mask = 0; mask < 16; mask = mask + 1)
            run_transfer(T4_OVERRIDE == 0 ? 1 : 2, 1, mask[3:0]);
        // Abort a genuinely stretched pending request through common reset.
        req = 1; mem_wait = 1; wr = 0;
        while (!busy) tick();
        repeat (70) tick();
        if (!busy || ready) $fatal(1, "indefinite wait completed early");
        rst = 1; tick(); tick(); req = 0; rst = 0; mem_wait = 0;
        if (busy || ready || oe != 0 || !not_rd || not_wrb != 4'hf)
            $fatal(1, "reset did not cancel waiting transfer");
        run_transfer(0, 0, 0);
        $display("MemWait figure%0d early%0d temporal PASS", CASE, EARLY);
        done = 1;
    end
endmodule

module tb_mem_t425_wait;
    wire [21:0] done;
    wait_case #(0, 0) c0(done[0]);
    wait_case #(1, 0) c1(done[1]);
    wait_case #(2, 0) c2(done[2]);
    wait_case #(0, 1) c3(done[3]);
    wait_case #(1, 1) c4(done[4]);
    wait_case #(2, 1) c5(done[5]);
    genvar t4, t5, t6, early;
    generate
        for (t4 = 0; t4 < 2; t4 = t4 + 1) begin : g_t4
            for (t5 = 0; t5 < 2; t5 = t5 + 1) begin : g_t5
                for (t6 = 0; t6 < 2; t6 = t6 + 1) begin : g_t6
                    for (early = 0; early < 2; early = early + 1) begin : g_early
                        wait_case #(.T4_OVERRIDE(3 + t4), .T5(1 + 3*t5),
                                    .T6(1 + 3*t6), .EARLY(early)) geometry(
                            done[6 + (((t4*2 + t5)*2 + t6)*2 + early)]);
                    end
                end
            end
        end
    endgenerate
    initial begin wait (&done); $finish; end
    initial begin #100000; $fatal(1, "MemWait fixture timeout"); end
endmodule
