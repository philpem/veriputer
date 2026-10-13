// Independent pin-level timeline checks. Testbench SystemVerilog is deliberate;
// the hardware module remains portable Verilog-2001.
module bus_case #(
    parameter integer T1=4, T2=4, T3=4, T4=4, T5=4, T6=4,
    parameter integer EARLY=0, S1=31, D2=30, D3=30, D4=18
)(output reg done);
    reg clk=0;
    always #5 clk=~clk;
    reg rst=1, req=0, wr=0;
    reg [31:0] addr=32'h13579bde, wdata=32'ha5963cc3;
    reg [3:0] mask=0;
    reg [31:0] din=0;
    wire ready, busy, rd;
    wire [31:0] dout, rdata;
    wire [3:0] oe, wb;
    wire [4:0] s;
    mem_t425bus #(.T1_TM(T1),.T2_TM(T2),.T3_TM(T3),.T4_TM(T4),
        .T5_TM(T5),.T6_TM(T6),.EARLY_WRITE(EARLY),.S1_TM(S1),
        .S2_DELAY_TM(D2),.S3_DELAY_TM(D3),.S4_DELAY_TM(D4)) dut(
        .config_load_i(1'b0), .config_fields_i(47'b0),
        .manual_refresh_req_i(1'b0), .manual_refresh_dummy_i(1'b0),
        .manual_refresh_count_i(4'd1), .periodic_enable_i(1'b0),
        .config_ready_o(), .config_loaded_o(), .config_error_o(),
        .refresh_done_o(), .manual_refresh_error_o(),
        .dma_req_i(1'b0), .dma_enable_i(1'b0), .dma_granted_o(), .dma_pending_o(),
        .clk_i(clk),.rst_i(rst),.clockin_tick_i(1'b0),.not_mem_rf_o(),.refresh_pending_o(),.mem_wait_i(1'b0),.req_i(req),.wr_i(wr),.addr_i(addr),
        .wbe_i(mask),.wdata_i(wdata),.ready_o(ready),.rdata_o(rdata),
        .pad_data_i(din),.pad_data_o(dout),.pad_oe_o(oe),
        .not_mem_rd_o(rd),.not_mem_wrb_o(wb),.not_mem_s_o(s),.busy_o(busy));
    // Count the actual observed Tm intervals independently of DUT state.
    localparam integer A_END=T1+T2;
    localparam integer RD_START=T1+T2+T3;
    localparam integer SAMPLE=T1+T2+T3+T4+T5;
    localparam integer RAW=SAMPLE+T6;
    localparam integer LENGTH=RAW+(RAW%2);
    integer m,n;
    integer processor_slot=0;
    always @(posedge clk) begin
        if(rst) processor_slot=0;
        else processor_slot=processor_slot+1;
    end
    integer expected_s2,expected_s3,expected_s4;
    reg [3:0] saved_mask;
    reg [31:0] saved_addr,saved_data;

    task tick;
        @(posedge clk); #1;
    endtask
    task check_transaction(input bit write_mode,input integer byte_mask);
        integer start_wait;
        begin
            @(negedge clk);
            wr=write_mode; mask=byte_mask[3:0]; req=1;
            addr=32'h13579bde; wdata=32'ha5963cc3;
            saved_addr=addr; saved_data=wdata; saved_mask=mask;
            start_wait=0;
            while(!busy) begin
                tick(); start_wait=start_wait+1;
                if(start_wait>2) $fatal(1,"request not captured within two Tm");
            end
            if(processor_slot%2!=1) $fatal(1,"T1 began on falling processor boundary");
            // Corrupt live request payload: pads must use captured request.
            @(negedge clk);
            addr=32'hffffffff; wdata=32'h0; mask=~saved_mask; wr=~write_mode;
            for(n=0;n<LENGTH;n=n+1) begin
                din=(n<SAMPLE-1)?32'h11223344:32'hdeadbeef;
                #1;
                if(!busy || ready) $fatal(1,"early completion at Tm%0d",n);
                if(n<A_END) begin
                    if(oe!==4'hf || dout!=={saved_addr[31:2],1'b1,!write_mode})
                        $fatal(1,"address/OE mismatch at Tm%0d",n);
                end else if(write_mode && n<LENGTH) begin
                    if(oe!==saved_mask || dout!==saved_data)
                        $fatal(1,"write/OE mismatch Tm%0d mask%0h",n,saved_mask);
                end else if(oe!==4'h0) $fatal(1,"read/E bus not released Tm%0d",n);
                if(rd !== !( !write_mode && n>=RD_START && n<SAMPLE))
                    $fatal(1,"read strobe mismatch Tm%0d",n);
                if(wb !== ((write_mode && n>=(EARLY?A_END:RD_START) && n<SAMPLE)
                           ? ~saved_mask : 4'hf)) $fatal(1,"write strobe mismatch Tm%0d",n);
                if(s[0] !== !(n>=T1 && n<SAMPLE)) $fatal(1,"S0 mismatch Tm%0d",n);
                if(s[1] !== !(S1!=0 && n>=T1 && n<T1+S1 && n<LENGTH))
                    $fatal(1,"S1 mismatch Tm%0d",n);
                expected_s2=!(D2!=0 && n>=T1+D2 && n<SAMPLE);
                expected_s3=!(D3!=0 && n>=T1+D3 && n<SAMPLE);
                expected_s4=!(D4!=0 && n>=T1+D4 && n<SAMPLE);
                if(s[4:2] !== {expected_s4[0],expected_s3[0],expected_s2[0]})
                    $fatal(1,"delayed strobe mismatch Tm%0d",n);
                tick();
                if(!write_mode && n==SAMPLE-1 && rdata!==32'hdeadbeef)
                    $fatal(1,"read not sampled at end T5");
                if(n<LENGTH-1) @(negedge clk);
            end
            if(!ready || busy || oe!==0 || !rd || wb!==4'hf || s!==5'h1f)
                $fatal(1,"completion/idle outputs mismatch length%0d",LENGTH);
            // A retained high req cannot duplicate the side effect.
            din=32'h76543210;
            repeat(8) begin
                tick();
                if(ready || busy) $fatal(1,"high completed request replayed");
                if(!write_mode && rdata!==32'hdeadbeef)
                    $fatal(1,"read data changed after sample");
            end
            @(negedge clk); req=0;
            tick();
            @(negedge clk);
        end
    endtask
    initial begin
        done=0;
        tick(); tick();
        @(negedge clk); rst=0;
        check_transaction(0,15);
        for(m=0;m<16;m=m+1) check_transaction(1,m);
        // Reset cancels a captured request, clears response and releases pads.
        @(negedge clk); req=1; wr=1; mask=15;
        tick(); tick();
        @(negedge clk); rst=1;
        tick();
        if(busy || ready || oe!==0 || s!==5'h1f || wb!==4'hf || !rd)
            $fatal(1,"reset failed to release pads/cancel transaction");
        done=1;
    end
endmodule

module tb_mem_t425bus;
    wire [4:0] done;
    // Default = 24Tm; fastest table5.9 timing = 6Tm. Mixed totals test E.
    bus_case c0(done[0]);
    bus_case #(.T1(1),.T2(1),.T3(1),.T4(1),.T5(1),.T6(1),
               .EARLY(1),.S1(1),.D2(1),.D3(2),.D4(3)) c1(done[1]);
    bus_case #(.T1(1),.T2(2),.T3(3),.T4(4),.T5(1),.T6(2),
               .S1(0),.D2(31),.D3(31),.D4(31)) c2(done[2]);
    bus_case #(.EARLY(1),.S1(3),.D2(3),.D3(7),.D4(11)) c3(done[3]);
    bus_case #(.T1(4),.T2(1),.T3(2),.T4(3),.T5(4),.T6(1),
               .S1(31),.D2(1),.D3(31),.D4(31)) c4(done[4]);
    initial begin
        wait(&done);
        $display("mem_t425bus all checks passed");
        $finish;
    end
    initial begin
        #200000; $fatal(1,"timeout");
    end
endmodule
