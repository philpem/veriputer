`timescale 1ns/1ps
module tb_burst;
 reg clk=0,rst=1,manual=0,dummy=0,wait_pin=0,req=0;
 reg [3:0] count=8;
 always #1 clk=~clk;
 wire busy,done,error,ready,rf,pending,rd;
 wire [31:0] pad,data;
 wire [3:0] oe,wb;
 wire [4:0] s;
 mem_t425bus #(.REFRESH_ENABLED(0),.T1_TM(1),.T2_TM(2),.T3_TM(1),
  .T4_TM(1),.T5_TM(1),.T6_TM(1),.S1_TM(3),.S2_DELAY_TM(0),
  .S3_DELAY_TM(2),.S4_DELAY_TM(31)) dut(
  .dma_req_i(1'b0), .dma_enable_i(1'b0), .dma_granted_o(), .dma_pending_o(),
        .clk_i(clk),.rst_i(rst),.mem_wait_i(wait_pin),.clockin_tick_i(1'b0),
  .periodic_enable_i(1'b0),.config_load_i(1'b0),.config_fields_i(47'd0),
  .config_ready_o(),.config_loaded_o(),.config_error_o(),
  .manual_refresh_req_i(manual),.manual_refresh_dummy_i(dummy),
  .manual_refresh_count_i(count),.manual_refresh_error_o(error),.refresh_done_o(done),
  .req_i(req),.wr_i(1'b0),.addr_i(32'h1000),.wbe_i(4'hf),.wdata_i(32'b0),
  .ready_o(ready),.rdata_o(data),.pad_data_i(32'h87654321),
  .pad_data_o(pad),.pad_oe_o(oe),.not_mem_rd_o(rd),.not_mem_wrb_o(wb),
  .not_mem_s_o(s),.not_mem_rf_o(rf),.refresh_pending_o(pending),.busy_o(busy));
 task step;begin @(posedge clk);#0.1;end endtask
 integer row=0;
 task burst(input bit quiet,input integer quantity,input bit wait_first);
 integer unit,n,length,t5,readies;
 begin
  @(negedge clk);manual=1;dummy=quiet;count=quantity[3:0];wait_pin=quiet||wait_first;
  while(!busy)step();
  // Normal request is offered only after the manual owner captured;
  // it must not steal any of the consecutive cycles.
  @(negedge clk);req=1;
  for(unit=0;unit<quantity;unit=unit+1) begin
   length=(!quiet && wait_first && unit==0)?16:10;
   t5=length==16?14:7;
   for(n=0;n<length;n=n+1) begin
    if(!busy||done||ready||error||pending)$fatal(1,"burst owner/gap unit%0d offset%0d",unit,n);
    if(quiet) begin
     if(oe!=0||s!=31||!rf||!rd||wb!=15)$fatal(1,"quiet burst pin activity");
    end else begin
     if(rf!==(n==0))$fatal(1,"Rf cycle width or missing R unit%0d offset%0d",unit,n);
     if(n>=1 && n<5) begin
      if(oe!=15||pad!=={1'b0,19'h7ffff,row[9:0],2'b01})$fatal(1,"burst row/address window");
     end else if(oe!=0)$fatal(1,"burst address not released");
     if(!rd||wb!=15)$fatal(1,"burst read/write strobes");
     if(s[0]!==!(n>=3 && n<t5+1))$fatal(1,"burst S0 window");
     if(s[1]!==!(n>=3 && n<6))$fatal(1,"burst S1 duration");
     if(s[2]!==!(n>=2 && n!=t5+1))$fatal(1,"burst zero T6/E marker");
     if(s[3]!==!(n>=5 && n<t5+1))$fatal(1,"burst delayed S3");
     if(s[4]!==1'b1)$fatal(1,"burst distant S4");
    end
    // Change offered metadata after capture; it must not alter the burst.
    if(unit==0 && n==2) begin dummy=~quiet;count=1;end
    if(!quiet && wait_first && unit==0 && n==12) begin
     @(negedge clk);wait_pin=0; // sampled LOW at following F13, T5 at R14.
    end
    step();
   end
   if(!quiet)row=row+1;
   if(unit<quantity-1 && (!busy||done||ready))$fatal(1,"idle gap between burst cycles");
  end
  if(busy||!done||ready)$fatal(1,"final burst completion channel");
  // Completed high manual cannot replay. The queued normal request now runs.
  wait_pin=0;
  readies=0;
  repeat(20)begin step();if(done||error)$fatal(1,"manual replay/error");if(ready)readies=readies+1;end
  if(readies!=1||data!==32'h87654321)$fatal(1,"normal request lost/interleaved/replayed");
  @(negedge clk);manual=0;req=0;wait_pin=0;
  repeat(3)step();
 end
 endtask
 task invalid(input [3:0] value);
 begin
  @(negedge clk);manual=1;count=value;
  while(!error)begin step();if(busy||done||ready)$fatal(1,"invalid burst accepted");end
  repeat(5)begin step();if(error||busy||done||ready)$fatal(1,"invalid request replay/fabricated done");end
  @(negedge clk);manual=0;repeat(3)step();
 end
 endtask
 initial begin
  step();step();@(negedge clk);rst=0;
  invalid(0);invalid(9);invalid(15);
  burst(1,8,0);
  burst(0,8,0);
  burst(0,8,1);
  burst(0,1,0);
  $display("manual physical/dummy8 zero-gap burst PASS");$finish;
 end
 initial begin #100000;$fatal(1,"timeout");end
endmodule
