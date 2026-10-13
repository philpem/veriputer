`timescale 1ns/1ps
module tb_mem_t425_bridge;
 parameter realtime CTRL_HALF=2.5;
 parameter integer PHASE=0;
 reg cpu_clk=0, ctrl_clk=0, rst=1;
 always #5 cpu_clk=~cpu_clk;
 initial begin #(PHASE); forever #(CTRL_HALF) ctrl_clk=~ctrl_clk; end
 reg req=0,wr=0;
 reg [31:0] addr=0,data=0;
 reg [3:0] be=0;
 wire ready,creq,cwr;
 wire [31:0] rdata,caddr,cdata;
 wire [3:0] cbe;
 reg crdy=0;
 reg [31:0] crdata=0;
 mem_t425_bridge dut(cpu_clk,ctrl_clk,rst,req,addr,wr,be,data,ready,rdata,
                     creq,caddr,cwr,cbe,cdata,crdy,crdata);
 reg active=0,armed=1;
 integer remaining=0,accepted=0,finished=0;
 reg [68:0] captured;
 // Controller stand-in requires a sampled low between transfers, pulses
 // ready once, and checks stable payload for every pending cycle.
 always @(posedge ctrl_clk) begin
  if(rst) begin active<=0;armed<=1;crdy<=0;end
  else begin
   crdy<=0;
   if(!creq) armed<=1;
   if(!active && armed && creq) begin
    active<=1;armed<=0;remaining<=(accepted%7)+1;
    captured<={caddr,cwr,cbe,cdata};accepted<=accepted+1;
   end else if(active) begin
    if(captured !== {caddr,cwr,cbe,cdata} || !creq)
     $fatal(1,"request changed while pending");
    if(remaining==0) begin
     crdy<=1;crdata<=caddr ^ cdata ^ {28'b0,cbe};
     active<=0;finished<=finished+1;
    end else remaining<=remaining-1;
   end
  end
 end
 task send(input integer k);
  integer timeout,before_count;
  reg [31:0] expect_data;
  begin
   @(negedge cpu_clk);req=1;addr=32'h1000+k*4;wr=k[4];
   be=k[3:0];data=32'h12340000+k;
   expect_data=addr ^ data ^ {28'b0,be};before_count=finished;
   timeout=0;
   while(!ready && timeout<200) begin @(negedge cpu_clk);timeout=timeout+1;end
   if(!ready || rdata!==expect_data) $fatal(1,"response mismatch %d",k);
   @(posedge cpu_clk);#1;
   // Keep req high after completion: this must not replay the transfer.
   repeat(k%3+1) @(negedge cpu_clk);
   if(ready || finished != before_count+1) $fatal(1,"completion replay");
   req=0;
   @(negedge cpu_clk);
  end
 endtask
 integer k,before_count;
 initial begin
  repeat(5) @(negedge cpu_clk);rst=0;
  for(k=0;k<64;k=k+1) send(k);
  // Abort after capture in both domains, before backend response.
  @(negedge cpu_clk);req=1;
  wait(active);@(negedge ctrl_clk);rst=1;req=0;
  repeat(5) @(negedge cpu_clk);
  if(creq || ready) $fatal(1,"reset request escaped");
  rst=0;
  for(k=64;k<96;k=k+1) send(k);
  repeat(10) @(negedge cpu_clk);
  if(accepted != finished+1 || finished != 96)
   $fatal(1,"count accepted%0d finished%0d",accepted,finished);
  $display("bridge temporal PASS phase=%0d half=%0.1f",PHASE,CTRL_HALF);$finish;
 end
 initial begin #100000;$fatal(1,"timeout");end
endmodule
