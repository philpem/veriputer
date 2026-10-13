// Reference coordinates: the falling-aperture HIGH sample F0 grants at F2
// (+4Tm) when idle; LOW F0 removes grant at F1 (+2Tm), activity resumes R1
// (+3Tm). The aperture lies just before the named falling edge, so F0 counts
// as the first following fall. No private state is forced or used as oracle.
module dma_case #(parameter integer ODD = 0, EARLY = 0)(output reg done = 0);
    localparam integer T = ODD != 0 ? 1 : 4;
    localparam integer T6 = ODD != 0 ? 2 : 4;
    localparam integer B2=T, B3=2*T, B4=3*T, B5=4*T, B6=5*T;
    localparam integer NOMINAL_TOTAL=B6+T6;
    localparam integer TOTAL=NOMINAL_TOTAL+(NOMINAL_TOTAL%2);
    reg clk=0,rst=1,req=0,wr=0,mem_wait=0,dma_req=0,dma_enable=1;
    reg periodic=0,clock_tick=0,auto_tick=0,config_load=0,manual_req=0;
    reg [3:0] manual_count=1,be=5;
    reg [31:0] addr=32'h1000,data=32'h76543210;
    wire ready,busy,grant,pending,refresh_pending,not_rd,not_rf;
    wire config_ready,config_loaded,config_error,refresh_done,manual_error;
    wire [31:0] rdata,pad_out;
    wire [3:0] oe,not_wrb;
    wire [4:0] not_s;
    integer next_k=0,last_k=-1,grant_rise=-1,grant_fall=-1;
    integer rf_count=0,normal_starts=0,ready_count=0;
    reg previous_grant=0,previous_rf=1,previous_s0=1;
    mem_t425bus #(.T1_TM(T),.T2_TM(T),.T3_TM(T),.T4_TM(T),.T5_TM(T),
                  .T6_TM(T6),.EARLY_WRITE(EARLY),.S1_TM(3),
                  .S2_DELAY_TM(1),.S3_DELAY_TM(2),.S4_DELAY_TM(3),
                  .REFRESH_ENABLED(1),.REFRESH_CLOCKIN_PERIODS(18)) dut (
        .clk_i(clk),.rst_i(rst),.req_i(req),.wr_i(wr),.addr_i(addr),
        .wbe_i(be),.wdata_i(data),.ready_o(ready),.rdata_o(rdata),
        .mem_wait_i(mem_wait),.dma_req_i(dma_req),.dma_enable_i(dma_enable),
        .dma_granted_o(grant),.dma_pending_o(pending),
        .clockin_tick_i(clock_tick),.periodic_enable_i(periodic),
        .config_load_i(config_load),.config_fields_i(47'b0),
        .config_ready_o(config_ready),.config_loaded_o(config_loaded),
        .config_error_o(config_error),.manual_refresh_req_i(manual_req),
        .manual_refresh_dummy_i(1'b0),.manual_refresh_count_i(manual_count),
        .manual_refresh_error_o(manual_error),.refresh_done_o(refresh_done),
        .pad_data_i(32'h89abcdef),.pad_data_o(pad_out),.pad_oe_o(oe),
        .not_mem_rd_o(not_rd),.not_mem_wrb_o(not_wrb),.not_mem_s_o(not_s),
        .not_mem_rf_o(not_rf),.refresh_pending_o(refresh_pending),.busy_o(busy)
    );
    task step;
        begin
            if(auto_tick)clock_tick=(next_k%4)==0;
            #1;clk=1;#1;clk=0;#1;
            if(rst) begin
                next_k=0;last_k=-1;previous_grant=0;previous_rf=1;previous_s0=1;
                grant_rise=-1;grant_fall=-1;rf_count=0;normal_starts=0;ready_count=0;
            end else begin
                last_k=next_k;next_k=next_k+1;
                if(grant!=previous_grant) begin
                    if(last_k%2!=1)$fatal(1,"DMA grant changed outside processor fall");
                    if(grant)grant_rise=last_k;else grant_fall=last_k;
                end
                if(grant && (oe!==0 || not_s!==5'h1f || not_wrb!==4'hf || !not_rd || !not_rf || ready))
                    $fatal(1,"DMA owner did not release every pad/strobe/response");
                if(!previous_rf && not_rf)rf_count=rf_count+1;
                if(previous_s0 && !not_s[0] && not_rf)begin
                    if(oe!==4'hf || pad_out!==((addr&32'hfffffffc)|(wr?32'd2:32'd3)))
                        $fatal(1,"native queued address/write payload changed");
                    normal_starts=normal_starts+1;
                end
                if(not_wrb!==4'hf && (oe!==be || not_wrb!==~be || pad_out!==data))
                    $fatal(1,"native queued byte-enable/data payload changed");
                if(ready)ready_count=ready_count+1;
                previous_grant=grant;previous_rf=not_rf;previous_s0=not_s[0];
            end
        end
    endtask
    task reset_bus;
        begin
            rst=1;req=0;wr=0;mem_wait=0;dma_req=0;dma_enable=1;
            periodic=0;clock_tick=0;auto_tick=0;config_load=0;manual_req=0;
            manual_count=1;addr=32'h1000;data=32'h76543210;be=5;
            step();step();rst=0;
        end
    endtask
    task wait_grant;
        integer n;
        begin n=0;while(!grant&&n<400)begin step();n=n+1;end
            if(!grant)$fatal(1,"DMA grant timed out");end
    endtask
    task low_sample(output integer sample_k);
        begin
            while(next_k%2!=1)step();
            dma_req=0;sample_k=next_k;step();
            if(!grant)$fatal(1,"LOW sample removed grant on same falling edge");
            step();if(!grant)$fatal(1,"grant removed before second following fall");
            step();if(grant || grant_fall!=sample_k+2)
                $fatal(1,"grant removal did not follow inclusive falling aperture");
        end
    endtask
    task check_slot(input integer k,input integer end_t5);
        reg [3:0] expected_oe,expected_wrb;
        reg [4:0] expected_s;
        begin
            expected_oe=k<B3?4'hf:wr?be:0;
            expected_wrb=(wr&&k>=(EARLY!=0?B3:B4)&&k<end_t5)?~be:4'hf;
            expected_s[0]=!(k>=B2&&k<end_t5);
            expected_s[1]=!(k>=B2&&k<B2+3);
            expected_s[2]=!(k>=B2+1&&k<end_t5);
            expected_s[3]=!(k>=B2+2&&k<end_t5);
            expected_s[4]=!(k>=B2+3&&k<end_t5);
            if(grant || oe!==expected_oe || not_wrb!==expected_wrb || not_s!==expected_s ||
                not_rd!==!(!wr&&k>=B4&&k<end_t5))
                $fatal(1,"DMA interrupted owned native pins odd%0d early%0d slot%0d",ODD,EARLY,k);
            if(wr&&k>=B3&&pad_out!==data)$fatal(1,"DMA changed owned write data");
        end
    endtask
    task normal_nonpreemption(input integer write_access,input integer notice);
        integer k,high_k,expected_grant,low_k;
        begin
            reset_bus();wr=write_access[0];req=1;
            high_k=NOMINAL_TOTAL-4;
            if(high_k%2!=1)high_k=high_k-1;
            high_k=high_k+2*notice;
            for(k=0;k<TOTAL;k=k+1)begin
                if(k==high_k)dma_req=1;
                step();check_slot(k,B6);
            end
            step();
            if(!ready || last_k!=TOTAL || (!wr && rdata!==32'h89abcdef) || (wr && rdata!==0))
                $fatal(1,"DMA changed native completion boundary/data");
            // The four-Tm early guarantee is primary. Later samples follow the
            // declared qualification pipeline, not a silicon fallback claim.
            expected_grant=TOTAL+1;
            if(high_k+4>expected_grant)expected_grant=high_k+4;
            wait_grant();
            if(grant_rise!=expected_grant)$fatal(1,"qualified grant time incorrect");
            low_sample(low_k);req=0;step();
        end
    endtask
    task idle_and_queued_native;
        integer low_k,n,before_starts;
        begin
            reset_bus();step();dma_req=1;step(); // F0 at k1.
            repeat(3)begin step();if(grant)$fatal(1,"idle grant came early");end
            step();if(!grant||grant_rise!=5)$fatal(1,"idle HIGH F0 did not grant F2");
            req=1;wr=1;addr=32'h2000;data=32'h12345678;be=4'ha;
            // Permission is startup gating, not an asynchronous grant revoke.
            dma_enable=0;config_load=1;
            repeat(8)begin step();
                if(!grant||ready||normal_starts!=0||config_ready||config_loaded||config_error)
                    $fatal(1,"dropping permission allowed work under active DMA");end
            dma_enable=1;config_load=0;
            low_sample(low_k);
            before_starts=normal_starts;
            step();
            if(last_k!=low_k+3 || oe!==4'hf || pad_out!==32'h2002)
                $fatal(1,"queued native activity did not resume at next-but-one rise");
            n=0;while(!ready&&n<100)begin step();n=n+1;end
            if(!ready||normal_starts!=before_starts+1||ready_count!=1)
                $fatal(1,"queued write did not complete exactly once");
            repeat(8)begin step();if(ready||normal_starts!=before_starts+1)
                $fatal(1,"held native request replayed after DMA");end
        end
    endtask
    task waited_native;
        integer k,t5_start,end_t5,end_cycle,low_k;
        begin
            reset_bus();req=1;mem_wait=1;
            t5_start=90;end_t5=t5_start+T;end_cycle=end_t5+T6;
            if(end_cycle%2!=0)end_cycle=end_cycle+1;
            for(k=0;k<end_cycle;k=k+1)begin
                if(k==1)dma_req=1;
                if(k==89)mem_wait=0;
                step();check_slot(k,end_t5);
            end
            step();if(!ready)$fatal(1,"waited transaction failed to finish before DMA");
            wait_grant();if(grant_rise!=end_cycle+1)$fatal(1,"DMA preempted/overdelayed waited cycle");
            low_sample(low_k);req=0;step();
        end
    endtask
    task refresh_priority_and_debt;
        integer n,low_k,before_refresh;
        begin
            reset_bus();periodic=1;auto_tick=1;req=1;mem_wait=1;
            step();dma_req=1;
            n=0;while(!refresh_pending&&n<200)begin step();n=n+1;end
            if(!refresh_pending||grant)$fatal(1,"refresh debt did not pend behind waited native");
            auto_tick=0;clock_tick=0;mem_wait=0;
            while(!ready)step();req=0;
            wait_grant();
            if(rf_count!=1||refresh_pending)$fatal(1,"outstanding refresh did not precede first grant");
            req=1;wr=1;addr=32'h2000;data=32'h12345678;be=4'ha;
            before_refresh=rf_count;
            repeat(18)begin clock_tick=1;step();clock_tick=0;repeat(3)step();end
            repeat(4)step();
            if(!grant||!refresh_pending||rf_count!=before_refresh||normal_starts!=1)
                $fatal(1,"debt during DMA revoked owner or serviced native/refresh");
            low_sample(low_k);step();
            if(last_k!=low_k+3||!busy||normal_starts!=1)
                $fatal(1,"pending refresh did not own resumed activity before queued native");
            n=0;while(!ready&&n<200)begin step();n=n+1;
                if(normal_starts>1&&rf_count!=before_refresh+1)
                    $fatal(1,"native overtook refresh after DMA");end
            if(!ready||rf_count!=before_refresh+1||normal_starts!=2||ready_count!=2)
                $fatal(1,"refresh/native resumption lost ownership or duplicated response");
        end
    endtask
    task simultaneous_deadline;
        integer n,low_k;
        begin
            reset_bus();periodic=1;clock_tick=1;
            repeat(17)step(); // 17 reference events, next falling edge is F17.
            clock_tick=0;dma_req=1;step();step();step();step();
            if(next_k!=21||grant)$fatal(1,"deadline fixture phase incorrect");
            clock_tick=1;step();clock_tick=0;
            if(grant)$fatal(1,"coincident initial DMA grant stole refresh deadline");
            wait_grant();if(rf_count!=1)$fatal(1,"coincident refresh was not serviced before DMA");
            low_sample(low_k);step();
        end
    endtask
    task indivisible_initial_burst;
        integer n,low_k;
        begin
            reset_bus();dma_req=1;manual_req=1;manual_count=8;dma_enable=0;
            step();dma_enable=1;
            n=0;
            while(!refresh_done&&n<1000)begin step();n=n+1;
                if(grant)$fatal(1,"DMA split an owned initial refresh burst");end
            if(!refresh_done||rf_count!=8||ready_count!=0)
                $fatal(1,"initial burst response ownership incorrect");
            manual_req=0;wait_grant();low_sample(low_k);step();
        end
    endtask
    initial begin
        idle_and_queued_native();
        normal_nonpreemption(0,0);normal_nonpreemption(1,0);
        normal_nonpreemption(0,1);normal_nonpreemption(1,2);
        waited_native();refresh_priority_and_debt();simultaneous_deadline();
        indivisible_initial_burst();
        $display("DMA pin/ownership odd%0d early%0d PASS",ODD,EARLY);done=1;
    end
endmodule
module tb_mem_t425_dma;
    wire [3:0] done;
    dma_case #(0,0)c0(done[0]);dma_case #(0,1)c1(done[1]);
    dma_case #(1,0)c2(done[2]);dma_case #(1,1)c3(done[3]);
    initial begin wait(&done);$finish;end
    initial begin #100000;$fatal(1,"DMA fixture timeout");end
endmodule
