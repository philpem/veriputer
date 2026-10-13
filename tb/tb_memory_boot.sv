// Actual pad ROM plus early internal link bootstrap through production ports.
module tb_memory_boot;
 reg cpu_clk=0,tm_clk=0,rst=1,power_rst=1,rom=1,boot=0;
 always #2 cpu_clk=~cpu_clk;
 always #1 tm_clk=~tm_clk;
 reg ce=0;
 integer slots=0;
 always @(negedge tm_clk) begin ce=(slots%4)==0;slots=slots+1;end
 reg [7:0] rx=0;
 reg rxvalid=0;
 wire ack,memory_ready,boot_done;
 wire [31:0] pdata;
 reg [31:0] pin_read_addr=0;
 reg [31:0] pin_rdata;
 wire [3:0] oe,wrb;
 wire [4:0] strobes;
 wire rd,rf;
 t425_memory_top #(.MEMORY_CONFIG_SOURCE(1),.MEMORY_PRESET(8),.INT_RAM_WORDS(1024),
 .POST_CONFIG_CLOCKIN_PERIODS(20)) dut(
 .dma_req_i(1'b0), .dma_granted_o(), .refresh_pending_o(),
        .clk_i(cpu_clk),.tm_clk_i(tm_clk),.clockin_ce_i(ce),.rst_i(rst),.power_rst_i(power_rst),
 .tick_i(1'b0),.analyse_i(1'b0),.errorin_i(1'b0),.eventreq_i(1'b0),
 .boot_iptr_i(32'h80000070),.boot_en_i(boot),.bootfromrom_i(rom),
 .mem_config_i(1'b1),.mem_wait_i(1'b0),.pad_data_i(pin_rdata),
 .pad_data_o(pdata),.pad_oe_o(oe),.not_mem_rd_o(rd),.not_mem_wrb_o(wrb),
 .not_mem_s_o(strobes),.not_mem_rf_o(rf),.memory_ready_o(memory_ready),.boot_done_o(boot_done),
 .link0_in_d_i(rx),.link0_in_valid_i(rxvalid),.link0_in_ack_o(ack),
 .link0_out_ack_i(1'b0),.link1_out_ack_i(1'b0),.link1_in_d_i(8'b0),.link1_in_valid_i(1'b0),
 .link2_out_ack_i(1'b0),.link2_in_d_i(8'b0),.link2_in_valid_i(1'b0),
 .link3_out_ack_i(1'b0),.link3_in_d_i(8'b0),.link3_in_valid_i(1'b0));
 always @(negedge tm_clk) if(oe==4'hf && pdata[1:0]==2'b11)
  pin_read_addr=pdata&32'hfffffffc;
 always @* begin
  case(pin_read_addr)
   32'h7ffffffc:pin_rdata=32'h006f4e4d;
   32'h7fffff00:pin_rdata=32'h0e604a22;
   default:pin_rdata=0;
  endcase
 end
 integer commits=0;
 reg link_phase=0;
 always @(negedge cpu_clk) if(!rst&&!power_rst) begin
  if(dut.u_top.trace_valid_o) begin
   if(!memory_ready) $fatal(1,"commit before memory ready");
   if(!link_phase) begin
    if(commits==0 && (dut.u_top.trace_pc_o!==32'h7ffffffe || dut.u_top.trace_a_o!==0))
     $fatal(1,"ROM entry incorrect");
    if(commits==1 && (dut.u_top.trace_pc_o!==32'h7fffff00 || dut.u_top.trace_a_o!==42))
     $fatal(1,"ROM LDC42 incorrect");
   end else if(commits==0 && (dut.u_top.trace_pc_o!==32'h80000070 || dut.u_top.trace_a_o!==42))
    $fatal(1,"link LDC42 incorrect pc%h a%h fn%h op%h boot_done%b boot_en%b ram28%h",dut.u_top.trace_pc_o,dut.u_top.trace_a_o,dut.u_top.trace_fn_o,dut.u_top.trace_op_o,boot_done,boot,dut.u_top.bram.mem[28]);
   commits=commits+1;
  end
 end
 task send_byte(input [7:0] value);
  integer count;
  begin
   @(negedge cpu_clk);rx=value;rxvalid=1;#0.1;count=0;
   while(!ack && count<100) begin @(negedge cpu_clk);count=count+1;end
   if(!ack) $fatal(1,"early byte ack timeout");
   @(negedge cpu_clk);rxvalid=0;#0.1;
  end
 endtask
 initial begin
  repeat(6) @(negedge cpu_clk);power_rst=0;rst=0;
  wait(commits>=2);
  @(negedge cpu_clk);rst=1;rom=0;boot=1;link_phase=1;
  repeat(6) @(negedge cpu_clk);commits=0;rst=0;
  // Internal count load can finish while memory initialization waits, but no
  // CPU instruction may execute until its independent memory hold releases.
  send_byte(4);send_byte(8'h22);send_byte(8'h4a);send_byte(8'h21);send_byte(8'hf5);
  if(dut.u_top.bram.mem[28]!==32'hf5214a22) $fatal(1,"bootstrap image bytes missing");
  if(!boot_done || memory_ready || commits!=0) $fatal(1,"early internal boot readiness ordering");
  wait(commits>=1);
  if(!memory_ready || !boot_done) $fatal(1,"readiness status conflated");
  $display("attached pad ROM FE/LDC42 and early internal link hold PASS");$finish;
 end
 initial begin #20000;$fatal(1,"timeout");end
endmodule
