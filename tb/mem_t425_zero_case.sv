// Source: IMS T425 datasheet table5.9 p32; zero table5.3 note7 / figure5.19.
// Independent factual expectations; no external reference files imported.
module mem_t425_zero_case #(parameter integer ZERO_MASK=7,T6=1,WAITED=0,EARLY=0)(output reg done=0);
 reg clk=0,rst=1,req=0,wr=0,memwait=0;
 reg [3:0] be=0;
 wire ready,busy,rd;
 wire [31:0] rdata;
 wire [3:0] wrb;
 wire [4:0] strobes;
 always #1 clk=~clk;
 localparam S2=(ZERO_MASK&1)!=0?0:1,S3=(ZERO_MASK&2)!=0?0:9,S4=(ZERO_MASK&4)!=0?0:2;
 mem_t425bus #(.T1_TM(1),.T2_TM(1),.T3_TM(2),.T4_TM(1),.T5_TM(1),.T6_TM(T6),
 .EARLY_WRITE(EARLY),.S1_TM(1),.S2_DELAY_TM(S2),.S3_DELAY_TM(S3),.S4_DELAY_TM(S4)) dut(
 .config_load_i(1'b0), .config_fields_i(47'b0),
        .manual_refresh_req_i(1'b0), .manual_refresh_dummy_i(1'b0),
        .manual_refresh_count_i(4'd1), .periodic_enable_i(1'b0),
        .config_ready_o(), .config_loaded_o(), .config_error_o(),
        .refresh_done_o(), .manual_refresh_error_o(),
        .dma_req_i(1'b0), .dma_enable_i(1'b0), .dma_granted_o(), .dma_pending_o(),
        .clk_i(clk),.rst_i(rst),.clockin_tick_i(1'b0),.not_mem_rf_o(),.refresh_pending_o(),.mem_wait_i(memwait),.req_i(req),.wr_i(wr),
 .addr_i(32'h1000),.wbe_i(be),.wdata_i(32'habcdef01),.ready_o(ready),
 .rdata_o(rdata),.pad_data_i(32'h12345678),.pad_data_o(),.pad_oe_o(),
 .not_mem_rd_o(rd),.not_mem_wrb_o(wrb),.not_mem_s_o(strobes),.busy_o(busy));
 integer k,m,b6,total;
 reg [4:0] expected;
 reg [3:0] expected_wrb;
 initial begin
  repeat(3) @(negedge clk);
  if(strobes!==5'h1f) $fatal(1,"reset policy");
  rst=0;
  // Table5.10 example3 has nominal T6 at age6. When MemWait remains high
  // through age8, the falling sample at age9 permits rising T5 at age10,
  // so actual T6 begins at age11. These are pin-event timeline expectations.
  b6=WAITED!=0 ? 11:6;total=b6+T6;total=total+total%2;
  for(m=0;m<17;m=m+1) begin
   wr=m!=0;be=m==0?4'hf:4'(m-1);memwait=WAITED!=0;req=1;
   while(!busy) @(negedge clk);
   k=0;
   while(busy) begin
    if(k==8) memwait=0;
    expected[0]=!(k>=1 && k<b6);
    expected[1]=!(k>=1 && k<2);
    expected[2]=S2==0 ? (k==b6) : !(k>=1+S2 && k<b6);
    expected[3]=S3==0 ? (k==b6) : !(k>=1+S3 && k<b6);
    expected[4]=S4==0 ? (k==b6) : !(k>=1+S4 && k<b6);
    expected_wrb=(wr && k>=(EARLY!=0?2:4) && k<b6)?~be:4'hf;
    if(strobes!==expected || wrb!==expected_wrb || rd!==!(wr==0 && k>=4 && k<b6))
     $fatal(1,"zero mask%0d t6%0d wait%0d early%0d age%0d s%h expected%h",ZERO_MASK,T6,WAITED,EARLY,k,strobes,expected);
    @(negedge clk);k=k+1;
   end
   if(k!=total || !ready || (!wr && rdata!==32'h12345678)) $fatal(1,"zero timing/read");
   repeat(3) begin @(negedge clk);if(busy||ready) $fatal(1,"zero replay");end
   req=0;memwait=0;repeat(2) @(negedge clk);
   if(strobes!==5'h1f) $fatal(1,"zero idle policy");
  end
  done=1;
 end
endmodule
