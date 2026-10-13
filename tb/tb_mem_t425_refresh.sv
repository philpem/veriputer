`timescale 1ns/1ps
// Periodic refresh pin checks: all four intervals, enabled/disabled presets,
// reference-edge phases, deferred ownership, waits, R/T/E windows, row wrap
// and reset recovery. Observe only emitted pins and public handshakes.
// Counter seeds/reload/coalescing are the documented portable model policy;
// this fixture does not qualify authentic initialisation, configuration or DMA.
module mem_refresh_case #(parameter integer PERIOD=18, PRESET=-1,
                       TARGET=3, LAST_TM=1, TICK_PHASE=0, COINCIDENT=0)(output reg done=0);
 reg clk=0,rst=1,tick=0,wait_pin=0,req=0,wr=0;
 reg [31:0] addr=32'h2468ace0,wdata=32'h76543210;
 reg [3:0] be=4'ha;
 always #12.5 clk=~clk;
 integer divider=0;
 // Processor=20MHz, controller=40MHz: eight 25ns Tm periods
 // per 200ns (5MHz) reference period. Both reference phases are tested.
 always @(negedge clk) begin
  if(rst) begin divider=TICK_PHASE;tick=0;end
  else begin
   tick=(divider==7);
   if(divider==7) divider=0;else divider=divider+1;
  end
 end
 wire ready,rf,pending,busy,rd;
 wire [31:0] rdata,pad;
 wire [3:0] oe,wb;
 wire [4:0] s;
 mem_t425bus #(.MEMORY_CONFIG_SOURCE(PRESET<0?2:1),
  .MEMORY_PRESET(PRESET<0?31:PRESET),.REFRESH_ENABLED(1),
  .REFRESH_CLOCKIN_PERIODS(PERIOD),
  .T1_TM(1),.T2_TM(1),.T3_TM(1),.T4_TM(1),.T5_TM(1),.T6_TM(LAST_TM),
  .S1_TM(3),.S2_DELAY_TM(0),.S3_DELAY_TM(2),.S4_DELAY_TM(31)) dut(
  .config_load_i(1'b0), .config_fields_i(47'b0),
        .manual_refresh_req_i(1'b0), .manual_refresh_dummy_i(1'b0),
        .manual_refresh_count_i(4'd1), .periodic_enable_i(1'b1),
        .config_ready_o(), .config_loaded_o(), .config_error_o(),
        .refresh_done_o(), .manual_refresh_error_o(),
        .dma_req_i(1'b0), .dma_enable_i(1'b0), .dma_granted_o(), .dma_pending_o(),
        .clk_i(clk),.rst_i(rst),.mem_wait_i(wait_pin),.clockin_tick_i(tick),
  .req_i(req),.wr_i(wr),.addr_i(addr),.wbe_i(be),.wdata_i(wdata),
  .ready_o(ready),.rdata_o(rdata),.pad_data_i(32'hdeadbeef),
  .pad_data_o(pad),.pad_oe_o(oe),.not_mem_rd_o(rd),
  .not_mem_wrb_o(wb),.not_mem_s_o(s),.not_mem_rf_o(rf),
  .refresh_pending_o(pending),.busy_o(busy));
 integer ticks=0,slots=0,completed=0,rf_position=-1,ready_count=0;
 integer expected_t5=5,expected_end=7,first_r_slot=-1;
 reg previous_rf=1,previous_busy=0,previous_pending=0,deadline_due=0;
 reg [9:0] expected_row=0;
 reg first_refresh_wait=1,coincidence_seen=0;
 integer timeout;
 task observe;
 begin
  if(rst) begin
   ticks=0;slots=0;completed=0;rf_position=-1;
   previous_rf=1;previous_busy=0;ready_count=0;expected_row=0;first_r_slot=-1;previous_pending=0;deadline_due=0;
   if(busy||ready||!rf||pending||oe!=0||s!=31||wb!=15||!rd)
    $fatal(1,"reset outputs");
  end else begin
   slots=slots+1;
   if(tick) ticks=ticks+1;
   if(PRESET>=0 && (pending||!rf)) $fatal(1,"disabled preset refreshed");
   if(PRESET<0 && ticks<PERIOD && pending) $fatal(1,"early deadline");

   if(previous_rf && !rf) begin
    rf_position=0;
    expected_t5=(completed==0 && first_refresh_wait)?91:5;
    expected_end=expected_t5+1+LAST_TM+((1+LAST_TM)%2);
    if(!previous_busy || slots!=first_r_slot+1) $fatal(1,"missing or stretched first R prefix");
   end else if(!rf) rf_position=rf_position+1;
   if(!rf) begin
    if(ready||!rd||wb!=15) $fatal(1,"refresh acknowledged normal request or read/write strobes");
    if(rf_position<3) begin
     if(oe!=15 || pad!={1'b0,19'h7ffff,expected_row,2'b01})
      $fatal(1,"refresh address/OE row %0d offset%0d pad%h",expected_row,rf_position,pad);
    end else if(oe!=0) $fatal(1,"refresh bus not released after T2");
    if(s[0]!==!(rf_position>=2 && rf_position<expected_t5+1))
     $fatal(1,"refresh S0 offset%0d T5%0d",rf_position,expected_t5);
    if(s[1]!==!(rf_position>=2 && rf_position<5)) $fatal(1,"S1 stretched with refresh wait");
    // R is inactive convention. Zero becomes active at T1, high first T6.
    if(s[2]!==!(rf_position>=1 && rf_position!=expected_t5+1))
     $fatal(1,"refresh zero strobe offset%0d",rf_position);
    if(s[3]!==!(rf_position>=4 && rf_position<expected_t5+1))
     $fatal(1,"refresh delayed S3");
    if(s[4]!==!(rf_position>=33 && rf_position<expected_t5+1))
     $fatal(1,"refresh delayed S4");
    if(rf_position==0 && (s!==31||!pending)) $fatal(1,"second R strobes/pending");
    if(rf_position==1 && pending) $fatal(1,"pending not consumed at T1");
   end
   if(!previous_rf && rf) begin
    if(rf_position+1!=expected_end) $fatal(1,"Rf width got%0d expected%0d",rf_position+1,expected_end);
    if(ready||busy) $fatal(1,"refresh completion became request completion");
    completed=completed+1;expected_row=expected_row+10'd1;
    rf_position=-1;
   end
   if(!previous_busy && busy && rf) begin
    if(pending) first_r_slot=slots;
    if(oe!=0||s!=31||!rd||wb!=15) begin
     // A normal transaction can also raise busy; only require R's idle
     // shape when it is pending and no unretired normal request owns it.
     if(pending) $fatal(1,"first R not quiet");
    end
   end
   if(ready) begin
    ready_count=ready_count+1;
    if(!rf) $fatal(1,"refresh ready");
   end
   if(PRESET<0 && slots%2==1 && deadline_due) begin
    if(!(rf_position==1 && !rf) && !pending) $fatal(1,"deadline not published at next rise");
    deadline_due=0;
   end
   if(PRESET<0 && ticks>0 && ticks%PERIOD==0 && tick && rf_position==1 && !rf) begin
    if(pending) $fatal(1,"coincident T1 did not consume deadline");
    coincidence_seen=1;
   end
   if(PRESET<0 && ticks>0 && ticks%PERIOD==0 && tick && !(rf_position==1 && !rf)) deadline_due=1;
   if(pending!==previous_pending && slots%2!=1)
    $fatal(1,"RefreshPending changed at processor fall");
   previous_pending=pending;
   previous_rf=rf;previous_busy=busy;
  end
 end
 endtask
 always @(posedge clk) begin #0.1;observe();end
 task step;
 begin @(posedge clk);#0.2;end
 endtask
 initial begin
  step();step();@(negedge clk);rst=0;
  if(PRESET>=0) begin
   while(ticks<216) step();
   @(negedge clk);req=1;
   while(!ready) step();
   @(negedge clk);req=0;
   repeat(8) step();
   if(ready_count!=1||completed!=0) $fatal(1,"disabled normal access");
  end else begin
   // A previously accepted normal access owns the bus even when three
   // periodic deadlines coalesce behind its MemWait hold.
   @(negedge clk);req=1;wait_pin=1;
   while(ticks<(COINCIDENT!=0?2*PERIOD-1:3*PERIOD+2)) begin
    step();
    if(!rf||ready) $fatal(1,"refresh preempted held normal request");
   end
   if(!pending) $fatal(1,"missing coalesced pending");
   @(negedge clk);wait_pin=0;
   while(!ready) step();
   if(rdata!==32'hdeadbeef) $fatal(1,"normal read capture");
   @(negedge clk);req=0;wait_pin=1;
   // Queue a stable normal write while refresh owns the pins.
   while(rf_position<10) step();
   @(negedge clk);req=1;wr=1;
   while(rf_position<89) step();
   @(negedge clk);wait_pin=0;
   while(completed<1) step();
   if(COINCIDENT!=0 && !coincidence_seen) $fatal(1,"coincident T1 case not exercised");
   while(!ready) step();
   if(oe!=0) $fatal(1,"normal write did not finish");
   @(negedge clk);req=0;
   first_refresh_wait=0;
   while(completed<TARGET) step();
   if(ready_count!=2) $fatal(1,"normal requests lost/replayed %0d",ready_count);
   if(rdata!==32'hdeadbeef) $fatal(1,"refresh changed normal read data");
   // Cancel the next refresh after its address phase begins. Common reset
   // releases every output and reseeds both model counters; next row is 0.
   while(rf_position<3) step();
   @(negedge clk);rst=1;
   step();step();
   @(negedge clk);rst=0;wait_pin=0;
   while(completed<1) step();
   @(negedge clk);req=1;wr=0;
   while(!ready) step();
   if(rdata!==32'hdeadbeef || ready_count!=1) $fatal(1,"reset recovery request");
   @(negedge clk);req=0;
   repeat(4) step();
  end
  done=1;
 end
 initial begin #4000000;$fatal(1,"timeout period%0d ticks%0d completed%0d pos%0d",PERIOD,ticks,completed,rf_position);end
endmodule
module tb_mem_t425_refresh;
 wire [8:0] done;
 mem_refresh_case #(.PERIOD(18),.TARGET(1025)) c0(done[0]);
 mem_refresh_case #(.PERIOD(36)) c1(done[1]);
 mem_refresh_case #(.PERIOD(54)) c2(done[2]);
 mem_refresh_case #(.PERIOD(72)) c3(done[3]);
 mem_refresh_case #(.PRESET(8)) c4(done[4]);
 mem_refresh_case #(.PRESET(9)) c5(done[5]);
 mem_refresh_case #(.PERIOD(18),.LAST_TM(2)) c6(done[6]);
 mem_refresh_case #(.PERIOD(36),.TICK_PHASE(1)) c7(done[7]);
 mem_refresh_case #(.PERIOD(18),.TICK_PHASE(1),.COINCIDENT(1)) c8(done[8]);
 initial begin wait(&done);$display("refresh interval/ownership/wait/rollover PASS");$finish;end
endmodule
