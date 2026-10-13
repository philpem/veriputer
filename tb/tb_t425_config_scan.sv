`timescale 1ns/1ps
module tb_t425_config_scan;
    parameter integer CLOCKIN_RATIO = 8;
    parameter integer POST_DELAY = 0;
    parameter integer ALL_CASES = 1;
    parameter integer DECISION_TICK = 0;
    reg cpu_clk = 0, tm_clk = 1, rst = 1, power_rst = 1, analyse = 0;
    always #2 cpu_clk = ~cpu_clk;
    always #1 tm_clk = ~tm_clk;
    integer clock_phase = 0, clock_events = 0, tm_edges = 0;
    wire clockin_ce = !rst && !power_rst && clock_phase == CLOCKIN_RATIO - 1;
    always @(posedge tm_clk) begin
        if (rst || power_rst) begin clock_phase <= (DECISION_TICK != 0 ? CLOCKIN_RATIO-1 : 0); clock_events = 0; tm_edges = 0; end
        else begin
            tm_edges = tm_edges + 1;
            if (clockin_ce) clock_events = clock_events + 1;
            clock_phase <= clock_phase == CLOCKIN_RATIO - 1 ? 0 : clock_phase + 1;
        end
    end
    reg [1:0] strap_mode = 0;
    reg [4:0] strap_bit = 0;
    reg [35:0] rom_bits = 0;
    reg req = 0, wr = 0;
    reg [31:0] addr = 32'h1000;
    reg [3:0] be = 4'hf;
    wire ready, memory_ready, retained_valid, retained_invalid, wait_limit, config_active;
    wire [31:0] rdata, pad_out, pad_in;
    wire [3:0] oe, not_wrb;
    wire [4:0] not_s;
    wire not_rd, not_rf, mem_config;
    integer scan_reads, native_pin_starts;
    t425_memory #(.POST_CONFIG_CLOCKIN_PERIODS(POST_DELAY)) dut (
        .dma_req_i(1'b0), .dma_granted_o(), .refresh_pending_o(),
        .cpu_clk_i(cpu_clk), .tm_clk_i(tm_clk), .clockin_ce_i(clockin_ce),
        .power_rst_i(power_rst), .rst_i(rst), .analyse_i(analyse),
        .mem_req_i(req), .mem_addr_i(addr), .mem_wr_i(wr), .mem_wbe_i(be),
        .mem_wdata_i(32'h12345678), .mem_ready_o(ready), .mem_rdata_o(rdata),
        .memory_ready_o(memory_ready), .retained_config_valid_o(retained_valid),
        .retained_config_invalid_o(retained_invalid), .config_wait_limit_o(wait_limit),
        .config_active_o(config_active), .mem_config_i(mem_config), .mem_wait_i(1'b0),
        .pad_data_i(pad_in), .pad_data_o(pad_out), .pad_oe_o(oe),
        .not_mem_rd_o(not_rd), .not_mem_wrb_o(not_wrb), .not_mem_s_o(not_s),
        .not_mem_rf_o(not_rf)
    );
    config_board_model board(tm_clk, rst | power_rst, strap_mode, strap_bit, rom_bits,
                             pad_out, oe, not_s[0], not_rd, not_rf, pad_in, mem_config,
                             native_pin_starts, scan_reads);

    // Literal expected fields are independent of the DUT's packed preset table.
    integer t1, t2, t3, t4, t5, t6, s1, s2, s3, s4, early, refresh, interval;
    integer b2, b3, b4, b5, b6, total;
    task expected_preset(input integer id);
        begin
            case (id)
                0: begin t1 = 1; t2 = 1; t3 = 1; t4 = 1; t5 = 1; t6 = 1; s1 = 30; s2 = 1; s3 = 3; s4 = 5; early = 0; refresh = 1; interval = 72; end
                1: begin t1 = 1; t2 = 2; t3 = 1; t4 = 1; t5 = 1; t6 = 2; s1 = 30; s2 = 1; s3 = 2; s4 = 7; early = 0; refresh = 1; interval = 72; end
                2: begin t1 = 1; t2 = 2; t3 = 1; t4 = 1; t5 = 2; t6 = 3; s1 = 30; s2 = 1; s3 = 2; s4 = 7; early = 0; refresh = 1; interval = 72; end
                3: begin t1 = 2; t2 = 3; t3 = 1; t4 = 1; t5 = 2; t6 = 3; s1 = 30; s2 = 1; s3 = 3; s4 = 8; early = 0; refresh = 1; interval = 72; end
                4: begin t1 = 1; t2 = 1; t3 = 1; t4 = 1; t5 = 1; t6 = 1; s1 = 3; s2 = 1; s3 = 2; s4 = 3; early = 1; refresh = 1; interval = 72; end
                5: begin t1 = 1; t2 = 1; t3 = 2; t4 = 1; t5 = 2; t6 = 1; s1 = 5; s2 = 1; s3 = 2; s4 = 3; early = 1; refresh = 1; interval = 72; end
                6: begin t1 = 2; t2 = 1; t3 = 2; t4 = 1; t5 = 3; t6 = 1; s1 = 6; s2 = 1; s3 = 2; s4 = 3; early = 1; refresh = 1; interval = 72; end
                7: begin t1 = 2; t2 = 2; t3 = 2; t4 = 1; t5 = 3; t6 = 2; s1 = 7; s2 = 1; s3 = 3; s4 = 4; early = 1; refresh = 1; interval = 72; end
                8: begin t1 = 1; t2 = 1; t3 = 1; t4 = 1; t5 = 1; t6 = 1; s1 = 30; s2 = 1; s3 = 2; s4 = 3; early = 1; refresh = 0; interval = 72; end
                9: begin t1 = 1; t2 = 1; t3 = 2; t4 = 1; t5 = 2; t6 = 1; s1 = 30; s2 = 2; s3 = 5; s4 = 9; early = 1; refresh = 0; interval = 72; end
                10: begin t1 = 2; t2 = 2; t3 = 2; t4 = 2; t5 = 4; t6 = 2; s1 = 30; s2 = 2; s3 = 3; s4 = 8; early = 0; refresh = 1; interval = 72; end
                11: begin t1 = 3; t2 = 3; t3 = 3; t4 = 3; t5 = 3; t6 = 3; s1 = 30; s2 = 2; s3 = 4; s4 = 13; early = 0; refresh = 1; interval = 72; end
                12: begin t1 = 1; t2 = 1; t3 = 2; t4 = 1; t5 = 2; t6 = 1; s1 = 4; s2 = 1; s3 = 2; s4 = 3; early = 1; refresh = 1; interval = 72; end
                13: begin t1 = 2; t2 = 1; t3 = 2; t4 = 1; t5 = 2; t6 = 2; s1 = 5; s2 = 1; s3 = 2; s4 = 3; early = 1; refresh = 1; interval = 72; end
                14: begin t1 = 2; t2 = 2; t3 = 2; t4 = 1; t5 = 3; t6 = 2; s1 = 6; s2 = 1; s3 = 3; s4 = 4; early = 1; refresh = 1; interval = 72; end
                15: begin t1 = 2; t2 = 1; t3 = 2; t4 = 3; t5 = 3; t6 = 3; s1 = 8; s2 = 1; s3 = 2; s4 = 3; early = 1; refresh = 1; interval = 72; end
                31: begin t1 = 4; t2 = 4; t3 = 4; t4 = 4; t5 = 4; t6 = 4; s1 = 31; s2 = 30; s3 = 30; s4 = 18; early = 0; refresh = 1; interval = 72; end
                default: begin t1=4;t2=4;t3=4;t4=4;t5=4;t6=4;s1=31;s2=30;s3=30;s4=18;early=0;refresh=1;interval=72;end
            endcase
        end
    endtask
    task expected_external(input integer example);
        begin
            case (example)
                1: begin t1 = 1; t2 = 2; t3 = 2; t4 = 1; t5 = 1; t6 = 2; s1 = 8; s2 = 3; s3 = 1; s4 = 4; early = 1; refresh = 0; interval = 18; end
                2: begin t1 = 1; t2 = 1; t3 = 2; t4 = 1; t5 = 1; t6 = 1; s1 = 0; s2 = 2; s3 = 7; s4 = 6; early = 0; refresh = 1; interval = 36; end
                3: begin t1 = 1; t2 = 1; t3 = 2; t4 = 1; t5 = 1; t6 = 2; s1 = 1; s2 = 0; s3 = 9; s4 = 2; early = 0; refresh = 1; interval = 54; end
                4: begin t1 = 1; t2 = 2; t3 = 2; t4 = 1; t5 = 1; t6 = 2; s1 = 1; s2 = 7; s3 = 5; s4 = 3; early = 1; refresh = 0; interval = 72; end
            endcase
        end
    endtask
    task derive;
        begin
            b2=t1; b3=b2+t2; b4=b3+t3; b5=b4+t4; b6=b5+t5;
            total=b6+t6; if (total%2 != 0) total=total+1;
        end
    endtask
    task set_rom;
        begin
            rom_bits = 0;
            rom_bits[1:0]=2'(t1-1); rom_bits[3:2]=2'(t2-1); rom_bits[5:4]=2'(t3-1);
            rom_bits[7:6]=2'(t4-1); rom_bits[9:8]=2'(t5-1); rom_bits[11:10]=2'(t6-1);
            rom_bits[16:12]=5'(s1); rom_bits[21:17]=5'(s2); rom_bits[26:22]=5'(s3);
            rom_bits[31:27]=5'(s4); rom_bits[33:32]=2'(interval/18-1);
            rom_bits[34]=1'(refresh); rom_bits[35]=early == 0;
        end
    endtask
    reg check_scan = 0, scan_started = 0, scan_ended = 0;
    reg native_monitor = 0, previous_rf = 1;
    integer next_pin = 0, rf_count = 0, rf_ticks = 0;
    integer last_rf_start = -1, rf_address_ticks = 0;
    integer native_slot = -1, native_cycles = 0, last_scan_edge = 0;
    integer ready_edge = 0, fast_refresh_init_delta = -1;
    integer ignored_decision_events = 0;
    reg [4:0] expected_s;
    reg [3:0] expected_oe, expected_wrb;
    integer k;
    function delayed_strobe(input integer coefficient, input integer slot);
        begin
            delayed_strobe = coefficient == 0 ? (slot == b6)
                : !(slot >= b2 + coefficient && slot < b6);
        end
    endfunction
    always @(negedge tm_clk) begin
        if (!rst && !power_rst) begin
            // The declared first active Tm release decision ignores a coincident
            // ClockIn event. All delay/window counts refer to subsequent events.
            if(tm_edges==1)ignored_decision_events=clock_events;
            if (check_scan && !scan_started && oe == 4'hf && pad_out == 32'hffffffff) begin
                if (clock_events != 144+ignored_decision_events) $fatal(1,"initial delay not144ClockIn: %0d",clock_events);
                scan_started = 1;
            end
            if (check_scan && scan_started && !scan_ended) begin
                if (next_pin < 32 && pad_out === (32'hffffffff << (next_pin+1)) && oe == 4'hf) begin
                    if (clock_events != 144+64+2*next_pin+ignored_decision_events)
                        $fatal(1,"strap transition%0d atClockIn%0d",next_pin,clock_events);
                    next_pin = next_pin + 1;
                end
                if (oe == 0) begin
                    if (next_pin != 32 || clock_events != 288+ignored_decision_events)
                        $fatal(1,"internal144window ended incorrectly");
                    scan_ended = 1;
                end
            end
            if (previous_rf && !not_rf) begin
                if (last_rf_start >= 0 && tm_edges-last_rf_start != total+2)
                    $fatal(1,"initial refresh cycles contained an idle gap");
                last_rf_start=tm_edges;
            end
            if (!not_rf) begin
                if (oe == 4'hf) begin
                    rf_address_ticks=rf_address_ticks+1;
                    if (pad_out[31] !== 0 || pad_out[30:12] !== 19'h7ffff ||
                        pad_out[1:0] !== 2'b01)
                        $fatal(1,"refresh address/indicator invalid");
                end
                if (not_s[0] !== !(rf_ticks>=1+b2 && rf_ticks<1+b6))
                    $fatal(1,"refresh S0 did not include correct R-prefix timing");
                rf_ticks = rf_ticks + 1;
                if (!not_rd || not_wrb !== 4'hf)
                    $fatal(1,"initial refresh asserted read/write");
            end
            if (!previous_rf && not_rf) begin
                if (rf_ticks != total+1) $fatal(1,"refresh pulse%0d expected%0d",rf_ticks,total+1);
                if (rf_address_ticks != 1+b3)
                    $fatal(1,"refresh address hold not secondR through endT2");
                rf_count = rf_count + 1;
                rf_ticks = 0;rf_address_ticks=0;
            end
            previous_rf = not_rf;
            if (scan_reads == 36 && last_scan_edge == 0) last_scan_edge = tm_edges;
            if (memory_ready && ready_edge == 0) ready_edge = tm_edges;
            if (refresh == 0 && scan_reads == 36 && last_scan_edge != 0 &&
                tm_edges > last_scan_edge + 4 && !memory_ready && native_slot < 0 &&
                !(oe == 4'hf && pad_out === ((addr & 32'hfffffffc) | (wr ? 2 : 3))) &&
                (oe !== 0 || not_s !== 5'h1f || not_wrb !== 4'hf || !not_rd || !not_rf))
                $fatal(1,"disabled refresh dummy initialization drove pins");
            if (native_monitor && native_slot < 0 && oe == 4'hf &&
                pad_out === ((addr & 32'hfffffffc) | (wr ? 2 : 3)) && not_rf)
                native_slot = 0;
            if (native_monitor && native_slot >= 0 && native_slot < total) begin
                expected_s[0]=!(native_slot>=b2 && native_slot<b6);
                expected_s[1]=!(native_slot>=b2 && native_slot<b2+s1);
                expected_s[2]=delayed_strobe(s2,native_slot);
                expected_s[3]=delayed_strobe(s3,native_slot);
                expected_s[4]=delayed_strobe(s4,native_slot);
                expected_oe=native_slot<b3 ? 4'hf : wr ? be : 0;
                expected_wrb=(wr && native_slot>=(early != 0 ? b3 : b4) && native_slot<b6) ? ~be : 4'hf;
                if (oe !== expected_oe || not_s !== expected_s || not_wrb !== expected_wrb ||
                    not_rd !== !(!wr && native_slot>=b4 && native_slot<b6))
                    $fatal(1,"selected native timing slot%0d",native_slot);
                if(wr && native_slot>=b3 && pad_out !== 32'h12345678)
                    $fatal(1,"selected native write data changed");
                native_slot = native_slot + 1;
                if (native_slot == total) begin native_cycles=native_cycles+1;native_monitor=0;end
            end
            if (ready && !memory_ready) $fatal(1,"native completion escaped startup hold");
        end
    end
    task reset_module(input integer cold, input integer analysed);
        begin
            @(negedge cpu_clk); rst=1; power_rst=cold[0]; analyse=analysed[0]; req=0;
            repeat (4) @(negedge cpu_clk);
            check_scan=analysed == 0; scan_started=0;scan_ended=0;next_pin=0;
            previous_rf=1;rf_count=0;rf_ticks=0;last_rf_start=-1;rf_address_ticks=0;
            native_slot=-1;native_cycles=0;
            last_scan_edge=0;ready_edge=0;ignored_decision_events=0;
            #0.1; rst=0;power_rst=0;
        end
    endtask
    task finish_request;
        integer n, before_count;
        begin
            before_count=native_pin_starts;
            n=0;
            while (!ready && n<100000) begin @(negedge cpu_clk);n=n+1;end
            if (!ready || rdata !== 32'hdeadbeef) $fatal(1,"pending native request never completed correctly");
            if (native_cycles != 1) $fatal(1,"expected one selected-timing native cycle");
            repeat (4) @(negedge cpu_clk);
            if (ready || native_cycles != 1 || native_pin_starts != before_count+1)
                $fatal(1,"held native request replayed on pins");
            req=0;repeat(4)@(negedge cpu_clk);
        end
    endtask
    task run_case(input integer mode, input integer pin, input integer example);
        integer n;
        begin
            strap_mode=mode[1:0];strap_bit=pin[4:0];
            // A conflicting faster ROM stream distinguishes preset precedence.
            expected_external(example);set_rom();
            if(mode==0 || mode==1) expected_preset(mode==1 ? 31 : pin);
            if(mode==2) begin t1=4;t2=4;t3=4;t4=4;t5=4;t6=4;s1=31;s2=31;s3=31;s4=31;early=0;refresh=1;interval=72;end
            derive();reset_module(1,0);
            req=1;wr=0;addr=32'h1000;be=4'hf;native_monitor=1;
            finish_request();
            if(scan_reads!=36 || !scan_ended || !retained_valid || retained_invalid || wait_limit)
                $fatal(1,"configuration status/scan count failed");
            if(rf_count != (refresh != 0 ? 8 : 0)) $fatal(1,"initial eight/dummy count%0d",rf_count);
            if(ready_edge-last_scan_edge < 8*(total+2)+POST_DELAY*CLOCKIN_RATIO)
                $fatal(1,"initialization/dummy duration shortened");
            if(mode==0 && pin==0) fast_refresh_init_delta=ready_edge-last_scan_edge;
            if(mode==0 && pin==8 && ready_edge-last_scan_edge!=fast_refresh_init_delta)
                $fatal(1,"quiet dummy duration differed from eight equivalent physical cycles");
            // Writes expose early/late polarity and selected byte lanes.
            native_slot=-1;native_cycles=0;native_monitor=1;
            addr=32'h2000;wr=1;be=4'h5;req=1;
            finish_request();
            wr=0;addr=32'h1000;be=4'hf;
            // Retained Analyse configuration survives raw reset; no scan or8init.
            reset_module(0,1);req=1;native_monitor=1;
            finish_request();
            if(scan_reads!=0 || rf_count!=0 || retained_invalid || !retained_valid)
                $fatal(1,"Analyse did not retain/bypass initialization");
            $display("config strapmode%0d pin%0d example%0d ratio%0d post%0d PASS",mode,pin,example,CLOCKIN_RATIO,POST_DELAY);
        end
    endtask
    integer id;
    initial begin
        expected_preset(31);derive();
        reset_module(1,1);req=1;
        repeat(30)@(negedge cpu_clk);
        if(!retained_invalid || retained_valid || memory_ready || ready || scan_reads!=0)
            $fatal(1,"undefined retained Analyse configuration not diagnosed");
        if(ALL_CASES != 0) begin
            for(id=0;id<16;id=id+1)run_case(0,id,1);
            run_case(0,31,1);run_case(0,16,1);run_case(0,23,1);run_case(0,30,1);
            run_case(1,31,1);run_case(2,0,1);
            for(id=1;id<=4;id=id+1)run_case(3,0,id);
        end else begin
            run_case(0,0,1);run_case(0,8,1);run_case(3,0,4);run_case(2,0,1);
        end
        $display("configuration pin-causal matrix PASS");$finish;
    end
    initial begin #10000000;$fatal(1,"configuration fixture timeout");end
endmodule
