`timescale 1ns/1ps
module tb_mem_t425_bridge_latency;
 parameter integer PHASE=0;
 reg cpu_clk=0,ctrl_clk=0,rst=1,req=0;
 always #5 cpu_clk=~cpu_clk;
 initial begin #(PHASE); forever #2.5 ctrl_clk=~ctrl_clk;end
 wire ready,creq,cwr,crdy,busy;
 wire [31:0] rdata,caddr,cdata,crdata;
 wire [3:0] cbe;
 mem_t425_bridge bridge(cpu_clk,ctrl_clk,rst,req,32'h1000,1'b0,4'hf,32'b0,
 ready,rdata,creq,caddr,cwr,cbe,cdata,crdy,crdata);
 mem_t425bus #(.T1_TM(1),.T2_TM(1),.T3_TM(1),.T4_TM(1),.T5_TM(1),.T6_TM(1))
 controller(.config_load_i(1'b0), .config_fields_i(47'b0),
        .manual_refresh_req_i(1'b0), .manual_refresh_dummy_i(1'b0),
        .manual_refresh_count_i(4'd1), .periodic_enable_i(1'b0),
        .config_ready_o(), .config_loaded_o(), .config_error_o(),
        .refresh_done_o(), .manual_refresh_error_o(),
        .dma_req_i(1'b0), .dma_enable_i(1'b0), .dma_granted_o(), .dma_pending_o(),
        .clk_i(ctrl_clk),.rst_i(rst),.clockin_tick_i(1'b0),.not_mem_rf_o(),.refresh_pending_o(),.mem_wait_i(1'b0),.req_i(creq),.wr_i(cwr),
 .addr_i(caddr),.wbe_i(cbe),.wdata_i(cdata),.ready_o(crdy),.rdata_o(crdata),
 .pad_data_i(32'hfeedbeef),.pad_data_o(),.pad_oe_o(),.not_mem_rd_o(),
 .not_mem_wrb_o(),.not_mem_s_o(),.busy_o(busy));
 realtime captured_at,controller_at,controller_ready_at,consumed_at;
 initial begin
  repeat(5) @(negedge cpu_clk);rst=0;
  @(negedge cpu_clk);req=1;
  @(posedge cpu_clk);captured_at=$realtime;
  wait(ready);
  @(posedge cpu_clk);consumed_at=$realtime;
  #0.1;
  if(rdata!==32'hfeedbeef) $fatal(1,"data mismatch");
  if(controller_ready_at-controller_at != 30.0) $fatal(1,"not six Tm");
  $display("fastest bridge phase=%0d capture-to-consume=%0.1fns=%0.1f CPU clocks; controller=%0.1fns=3 CPU clocks",
    PHASE,consumed_at-captured_at,(consumed_at-captured_at)/10.0,controller_ready_at-controller_at);
  req=0;repeat(4) @(negedge cpu_clk);$finish;
 end
 always @(posedge busy) controller_at=$realtime;
 always @(posedge crdy) controller_ready_at=$realtime;
 initial begin #10000;$fatal(1,"timeout");end
endmodule
