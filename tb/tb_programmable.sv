`timescale 1ns/1ps
module tb_programmable;
 reg clk=0,rst=1,tick=0,wait_pin=0,req=0,wr=0,load=0;
 reg manual=0,dummy=0,periodic=0;
 reg [46:0] fields=0;
 reg [31:0] pad_in=32'h12345679;
 always #1 clk=~clk;
 integer divider=0,total_ticks=0;
 always @(negedge clk) begin
  if(rst) begin divider=0;tick=0;end
  else begin tick=(divider==7);if(divider==7)divider=0;else divider=divider+1;end
 end
 always @(posedge clk) if(!rst&&tick) total_ticks=total_ticks+1;
 wire ready,busy,rf,pending,rd,load_ready,loaded,error,refresh_done;
 wire [31:0] data,pad;
 wire [3:0] oe,wb;
 wire [4:0] s;
 localparam [46:0] SLOW_DISABLED={3'd1,3'd2,3'd1,3'd1,3'd1,3'd2,
    5'd3,5'd0,5'd2,5'd31,1'b0,1'b0,7'd0};
 localparam [46:0] FAST_ENABLED={3'd1,3'd1,3'd1,3'd1,3'd1,3'd1,
    5'd3,5'd1,5'd2,5'd3,1'b0,1'b1,7'd36};
 mem_t425bus #(.T1_TM(1),.T2_TM(1),.T3_TM(1),.T4_TM(1),
  .T5_TM(1),.T6_TM(1),.S1_TM(3),.S2_DELAY_TM(1),.S3_DELAY_TM(2),.S4_DELAY_TM(3)) dut(
  .dma_req_i(1'b0), .dma_enable_i(1'b0), .dma_granted_o(), .dma_pending_o(),
        .clk_i(clk),.rst_i(rst),.clockin_tick_i(tick),.mem_wait_i(wait_pin),
  .config_load_i(load),.config_fields_i(fields),.config_ready_o(load_ready),
  .config_loaded_o(loaded),.config_error_o(error),
  .manual_refresh_req_i(manual),.manual_refresh_count_i(4'd1),.manual_refresh_error_o(),.manual_refresh_dummy_i(dummy),
  .refresh_done_o(refresh_done),.periodic_enable_i(periodic),
  .req_i(req),.wr_i(wr),.addr_i(32'h7fffff6c),.wbe_i(4'hf),.wdata_i(32'b0),
  .ready_o(ready),.rdata_o(data),.pad_data_i(pad_in),.pad_data_o(pad),
  .pad_oe_o(oe),.not_mem_rd_o(rd),.not_mem_wrb_o(wb),.not_mem_s_o(s),
  .not_mem_rf_o(rf),.refresh_pending_o(pending),.busy_o(busy));
 task step;begin @(posedge clk);#0.1;end endtask
 task apply(input [46:0] value,input bit valid);
 begin
  @(negedge clk);fields=value;load=1;
  if(!load_ready) $fatal(1,"idle load not ready");
  step();
  if(loaded!==valid || error===valid || busy) $fatal(1,"atomic load result");
  @(negedge clk);load=0;
  step();if(loaded||error)$fatal(1,"load result not pulse");
 end
 endtask
 task normal(input integer length,input integer sample);
 integer n;
 begin
  @(negedge clk);req=1;pad_in=32'h12345679;
  while(!busy)step();
  for(n=0;n<length;n=n+1) begin
   if(!busy||ready||!rf||refresh_done) $fatal(1,"normal duration %0d",n);
   if(n==sample) begin
    if(data!==32'h12345679) $fatal(1,"endT5 capture missing");
    pad_in=32'habcdef00;
   end
   step();
  end
  if(busy||!ready||data!==32'h12345679)$fatal(1,"normal sample/completion");
  @(negedge clk);req=0;
  repeat(3)step();
 end
 endtask
 task manual_cycle(input bit quiet,input integer length,input integer row);
 integer n,rf_low;
 begin
  @(negedge clk);manual=1;dummy=quiet;wait_pin=quiet;
  while(!busy)step();
  rf_low=0;
  for(n=0;n<length;n=n+1) begin
   if(!busy||ready||refresh_done||load_ready)$fatal(1,"manual duration");
   if(quiet) begin
    if(!rf||!rd||wb!=15||s!=31||oe!=0)$fatal(1,"dummy exposed pins");
   end else begin
    if(!rf)rf_low=rf_low+1;
    if(n==1 && (pad!={1'b0,19'h7ffff,row[9:0],2'b01}||oe!=15))
     $fatal(1,"manual row after dummy");
    if(!rd||wb!=15)$fatal(1,"manual read/write strobe");
   end
   step();
  end
  if(busy||ready||!refresh_done)$fatal(1,"manual completion channel");
  if(!quiet && rf_low!=length-1)$fatal(1,"manual Rf duration");
  // High manual request cannot replay, and changed dummy input after
  // capture cannot mutate the captured owner/payload.
  dummy=~quiet;
  repeat(12)begin step();if(busy||refresh_done||ready)$fatal(1,"manual replay");end
  @(negedge clk);manual=0;wait_pin=0;
  repeat(3)step();
 end
 endtask
 integer before_ticks;
 initial begin
  step();step();@(negedge clk);rst=0;
  normal(6,5);
  // An attempted load while a normal transaction waits is not accepted.
  @(negedge clk);req=1;wait_pin=1;
  while(!busy)step();
  @(negedge clk);fields=SLOW_DISABLED;load=1;
  step();if(load_ready||loaded||error)$fatal(1,"busy load mutated transaction");
  @(negedge clk);load=0;
  repeat(80)step();
  @(negedge clk);wait_pin=0;
  while(!ready)step();
  @(negedge clk);req=0;
  repeat(3)step();
  normal(6,5); // ignored busy load must not alter next normal cycle.
  apply(SLOW_DISABLED,1);
  normal(8,6);
  manual_cycle(1,10,0); // quiet even with MemWait HIGH; no row increment.
  manual_cycle(0,10,0); // physical allowed with refresh metadata disabled.
  manual_cycle(0,10,1);
  apply({3'd0,SLOW_DISABLED[43:0]},0);
  normal(8,6); // rejected fields preserve the previous atomic config.
  apply(FAST_ENABLED,1);
  @(negedge clk);periodic=1;before_ticks=total_ticks;
  while(total_ticks-before_ticks<10)step();
  @(negedge clk);periodic=0;
  repeat(400)begin step();if(pending||!rf||busy)$fatal(1,"periodic gate did not clear/freeze cadence");end
  @(negedge clk);periodic=1;before_ticks=total_ticks;
  while(!pending)begin step();if(total_ticks-before_ticks>36)$fatal(1,"missing restarted interval");end
  if(total_ticks-before_ticks!=36)$fatal(1,"periodic resume retained partial interval");
  while(!busy)step();
  while(busy)step();
  if(ready||refresh_done)$fatal(1,"periodic used owner completion channel");
  @(negedge clk);periodic=0;rst=1;
  step();step();
  @(negedge clk);rst=0;
  normal(6,5); // synchronous reset restores static defaults, no retention.
  $display("programmable atomic/manual/dummy/cadence PASS");$finish;
 end
 initial begin #100000;$fatal(1,"timeout");end
endmodule
