// Source: IMS T425 datasheet table5.9 p32; zero table5.3 note7 / figure5.19.
// Independent factual expectations; no external reference files imported.
// The fixture passes its own literal expected fields, independent of RTL decoding.
module mem_t425_preset_case #(parameter integer PIN=31,T1=4,T2=4,T3=4,T4=4,T5=4,T6=4,
 S1=31,S2=30,S3=30,S4=18,EARLY=0,REFRESH=1,INTERVAL=72)(output reg done=0);
 reg clk=0,rst=1,req=0,wr=0;
 reg [3:0] be=0;
 wire ready,busy,rd;
 wire [31:0] rdata,pdata;
 wire [3:0] oe,wrb;
 wire [4:0] strobes;
 always #1 clk=~clk;
 mem_t425bus #(.MEMORY_CONFIG_SOURCE(1),.MEMORY_PRESET(PIN)) dut(
 .config_load_i(1'b0), .config_fields_i(47'b0),
        .manual_refresh_req_i(1'b0), .manual_refresh_dummy_i(1'b0),
        .manual_refresh_count_i(4'd1), .periodic_enable_i(1'b0),
        .config_ready_o(), .config_loaded_o(), .config_error_o(),
        .refresh_done_o(), .manual_refresh_error_o(),
        .dma_req_i(1'b0), .dma_enable_i(1'b0), .dma_granted_o(), .dma_pending_o(),
        .clk_i(clk),.rst_i(rst),.clockin_tick_i(1'b0),.not_mem_rf_o(),.refresh_pending_o(),.mem_wait_i(1'b0),.req_i(req),.wr_i(wr),
 .addr_i(32'h12345678),.wbe_i(be),.wdata_i(32'habcdef01),.ready_o(ready),
 .rdata_o(rdata),.pad_data_i(32'h99887766),.pad_data_o(pdata),.pad_oe_o(oe),
 .not_mem_rd_o(rd),.not_mem_wrb_o(wrb),.not_mem_s_o(strobes),.busy_o(busy));
 integer k,m,n;
 reg [4:0] expected_s;
 reg [3:0] expected_wrb,expected_oe;
 reg expected_rd;
 localparam B2=T1,B3=T1+T2,B4=T1+T2+T3,B6=T1+T2+T3+T4+T5;
 localparam TOTAL=T1+T2+T3+T4+T5+T6;
 initial begin
  repeat(3) @(negedge clk);rst=0;
  if(dut.EFFECTIVE_REFRESH_ENABLED != REFRESH || dut.EFFECTIVE_REFRESH_CLOCKIN_PERIODS != INTERVAL)
   $fatal(1,"preset refresh metadata %0d",PIN);
  // Read, then all sixteen write masks. Hold completed request high to ensure
  // it cannot replay and sample a low before starting the next transfer.
  for(m=0;m<17;m=m+1) begin
   wr=(m!=0);be=m==0 ? 4'hf : 4'(m-1);req=1;
   while(!busy) @(negedge clk);
   k=0;
   while(busy) begin
    expected_s[0]=!(k>=B2 && k<B6);
    expected_s[1]=!(k>=B2 && k<B2+S1 && S1!=0);
    expected_s[2]=!(k>=B2+S2 && k<B6);
    expected_s[3]=!(k>=B2+S3 && k<B6);
    expected_s[4]=!(k>=B2+S4 && k<B6);
    expected_rd=!(wr==0 && k>=B4 && k<B6);
    expected_wrb=(wr && k>=(EARLY!=0 ? B3:B4) && k<B6) ? ~be : 4'hf;
    expected_oe=k<B3 ? 4'hf : (wr ? be : 4'h0);
    if(strobes !== expected_s || rd !== expected_rd || wrb !== expected_wrb || oe !== expected_oe)
     $fatal(1,"preset%0d mask%h age%0d s%h/%h rd%b/%b wrb%h/%h oe%h/%h",
      PIN,be,k,strobes,expected_s,rd,expected_rd,wrb,expected_wrb,oe,expected_oe);
    if(pdata !== (k<B3 ? (32'h12345678 | (wr ? 32'd2:32'd3)) : (wr ? 32'habcdef01:32'b0)))
     $fatal(1,"preset%0d bus data age%0d",PIN,k);
    @(negedge clk);k=k+1;
   end
   if(k != TOTAL+(TOTAL%2) || !ready || (!wr && rdata!==32'h99887766))
    $fatal(1,"preset%0d timing/read k%0d",PIN,k);
   repeat(3) begin @(negedge clk);if(busy || ready) $fatal(1,"replay");end
   req=0;repeat(2) @(negedge clk);
   if(strobes!==5'h1f) $fatal(1,"idle policy");
  end
  done=1;
 end
endmodule
