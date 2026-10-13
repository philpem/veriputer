`timescale 1ns/1ps
// Public native-ROM lifecycle; private counter observations are diagnostic.
module analyse_slice_case #(parameter integer HOLD_TICKS=4096)(
 output reg done=0,output integer release_cycles=0,output integer release_writes=0,
 output reg slice_fault=0,output reg np_seen=0,
 output reg [31:0] reset_a=0,reset_b=0,reset_w=0,reset_i=0);
 reg clk=0,rst=1,analyse=0,timer_tick=0;
 wire req,wr,ready,trace,halted,cpu_write;
 wire [31:0] addr,wdata,rdata,pc,a,hi,lo,write_addr,write_data;
 wire [3:0] be,fn;wire [31:0] op;
 t425_top #(.MEMORY_BACKEND(1),.INT_RAM_WORDS(32),.SELF_TICK(0)) dut(
  .memory_init_hold_i(1'b0),
        .clk_i(clk),.rst_i(rst),.tick_i(timer_tick),.analyse_i(analyse),
  .bootfromrom_i(1'b1),.boot_en_i(1'b0),.boot_iptr_i(32'h80000070),
  .load_en_i(1'b0),.load_widx_i(32'b0),.load_data_i(32'b0),
  .errorin_i(1'b0),.eventreq_i(1'b0),.timer_hi_o(hi),.timer_lo_o(lo),
  .trace_valid_o(trace),.trace_pc_o(pc),.trace_fn_o(fn),.trace_op_o(op),.trace_a_o(a),
  .wr_valid_o(cpu_write),.wr_addr_o(write_addr),.wr_data_o(write_data),.halted_o(halted),
  .ext_mem_req_o(req),.ext_mem_wr_o(wr),.ext_mem_addr_o(addr),
  .ext_mem_wbe_o(be),.ext_mem_wdata_o(wdata),.ext_mem_ready_i(ready),.ext_mem_rdata_i(rdata),
  .link0_in_d_i(8'b0),.link0_in_valid_i(1'b0),.link0_out_ack_i(1'b0),
  .link1_in_d_i(8'b0),.link1_in_valid_i(1'b0),.link1_out_ack_i(1'b0),
  .link2_in_d_i(8'b0),.link2_in_valid_i(1'b0),.link2_out_ack_i(1'b0),
  .link3_in_d_i(8'b0),.link3_in_valid_i(1'b0),.link3_out_ack_i(1'b0));
 integer completed;wire [3:0] lanes;wire full_write;
 analyse_startup_memory memory(clk,rst,req,wr,addr,wdata,be,ready,rdata,completed,lanes,full_write);
 task step;begin #1;clk=1;#1;clk=0;#1;end endtask
 integer n;reg [31:0] halted_i,halted_w;
 initial begin
  step();step();rst=0;n=0;
  while(!(trace&&fn==4&&a==42)&&n<500)begin step();n=n+1;end
  if(n==500)$fatal(1,"cold ROM failed");
  analyse=1;
  while(!halted&&n<1000)begin step();n=n+1;end
  if(!halted)$fatal(1,"Analyse did not halt before reset");
  halted_i=dut.core.analyse_iptr_r;halted_w=dut.core.analyse_wdesc_r;
  rst=1;step();step();rst=0;
  reset_a=dut.core.areg;reset_b=dut.core.breg;reset_w=dut.core.wdesc;
  reset_i=dut.core.fetch_addr|{30'b0,dut.core.fetch_ibyte};
  if(halted_w!==32'h800000b1)$fatal(1,"cold workspace did not move");
  if(reset_a!==halted_i||reset_b!==halted_w||reset_w!==32'h80000071||reset_i!==32'h7ffffffe)
   $fatal(1,"Analyse table3.3 registers changed");
  timer_tick=1;
  for(n=1;n<=HOLD_TICKS;n=n+1)begin
   step();
   if(req||trace||cpu_write||dut.core.fetch_ram_re_o||dut.core.cpu_ram_re_o)
    $fatal(1,"held Analyse ROM startup performed work");
   if(dut.core.slice_ticks_r!=0||dut.core.slice_count_r!=0)slice_fault=1;
   if(dut.core.status_reg[1])$fatal(1,"GotoSNP set before deschedule");
   if(n==1024||n==2048||n==4096)
    $display("HELD %0d hi=%0d lo=%0d slice_ticks=%0d slice_count=%0d",
     n,hi,lo,dut.core.slice_ticks_r,dut.core.slice_count_r);
  end
  if(hi!==32'(HOLD_TICKS)||lo!==32'(HOLD_TICKS/64))$fatal(1,"global timers stopped or changed");
  timer_tick=0;analyse=0;
  while(!(trace&&fn==4&&a==42)&&release_cycles<500)begin
   step();release_cycles=release_cycles+1;
   if(cpu_write)begin
    release_writes=release_writes+1;
    $display("RELEASE_WRITE held=%0d addr=%h data=%h",HOLD_TICKS,write_addr,write_data);
   end
   if(dut.core.status_reg[1])np_seen=1;
  end
  if(release_cycles==500)$fatal(1,"Analyse release failed bootstrap");
  $display("RELEASE held=%0d cycles=%0d writes=%0d np=%0d slice_fault=%0d",HOLD_TICKS,release_cycles,release_writes,np_seen,slice_fault);
  done=1;
 end
endmodule
module tb_analyse_startup_slice;
 wire [1:0] done,fault,np;
 wire [31:0] a0,b0,w0,i0,a1,b1,w1,i1;
 wire integer cycles0,cycles1,writes0,writes1;
 analyse_slice_case #(.HOLD_TICKS(0)) baseline(done[0],cycles0,writes0,fault[0],np[0],a0,b0,w0,i0);
 analyse_slice_case #(.HOLD_TICKS(4096)) held(done[1],cycles1,writes1,fault[1],np[1],a1,b1,w1,i1);
 initial begin
  wait(&done);
  if({a0,b0,w0,i0}!={a1,b1,w1,i1})$fatal(1,"hold changed reset registers");
  if(|fault|| |np || writes0!=0||writes1!=0||cycles0!=cycles1)
   $fatal(1,"Analyse wait consumed slice: faults%0b np%0b writes%0d/%0d cycles%0d/%0d",fault,np,writes0,writes1,cycles0,cycles1);
  $display("Analyse ROM slice hold/global clocks/release baseline PASS");$finish;
 end
 initial begin #100000;$fatal(1,"timeout");end
endmodule

// Functional native responder: word contents and latency, not T425 bus pins.
// Audit-specific read-only ROM provides entry, ldc42, ajw+16 and a loop.
// Byte-writable SRAM occupies 0x80000000..0x800003ff. Native addresses remain
// byte addresses; word lookup ignores their bottom two bits.
module analyse_startup_memory #(parameter integer READ_DELAY = 0) (
    input wire clk, rst, req, wr,
    input wire [31:0] addr, wdata,
    input wire [3:0] wbe,
    output wire ready,
    output reg [31:0] rdata,
    output integer completed,
    output reg [3:0] byte_lanes,
    output reg full_write
);
    reg [31:0] ram [0:255];
    reg pending = 0;
    reg [31:0] held_addr, held_data;
    reg [3:0] held_be;
    reg held_wr;
    integer delay_left, i;
    integer writes_completed = 0;

    // Ready completes the captured request on the following rising edge.
    assign ready = pending && delay_left == 0;

    initial begin
        completed = 0;
        byte_lanes = 0;
        full_write = 0;
        rdata = 0;
        for (i = 0; i < 256; i = i + 1) ram[i] = 0;
    end

    always @(posedge clk) begin
        if (rst) begin
            // Reset cancels pending work and clears observations, retaining SRAM.
            pending <= 0;
            completed <= 0;
            writes_completed <= 0;
            byte_lanes <= 0;
            full_write <= 0;
        end else if (!pending && req) begin
            pending <= 1;
            held_addr <= addr;
            held_data <= wdata;
            held_be <= wbe;
            held_wr <= wr;
            // Exercise completion one through four edges after capture.
            delay_left <= (!wr && READ_DELAY != 0) ? READ_DELAY : completed % 4;
            if ((addr & 32'hfffffffc) == 32'h7ffffffc)
                rdata <= 32'h006f4e4d;
            else if ((addr & 32'hfffffffc) == 32'h7fffff00)
                rdata <= 32'hb0214a22; // ldc42; ajw+16, then loop in next word
            else if ((addr & 32'hfffffffc) == 32'h7fffff04)
                rdata <= 32'h00000e60; // nfix0;j-2
            else if (addr >= 32'h7fffff00 && addr < 32'h7ffffffc)
                rdata <= 32'h0e600000; // inert loop/prefetch ROM fill for this audit
            else if (addr >= 32'h80000000 && addr < 32'h80000400)
                rdata <= ram[(addr - 32'h80000000) >> 2];
            else $fatal(1, "unexpected external address %h", addr);
        end else if (pending) begin
            if (!req || {addr, wr, wbe, wdata} !==
                        {held_addr, held_wr, held_be, held_data})
                $fatal(1, "native payload changed before completion");
            if (delay_left != 0) delay_left <= delay_left - 1;
            else begin
                pending <= 0;
                completed <= completed + 1;
                // Apply and count each write only on its completion edge.
                if (held_wr) begin
                    writes_completed <= writes_completed + 1;
                    if (held_addr < 32'h80000000)
                        $fatal(1, "write to read-only ROM");
                    if (held_be == 4'hf) full_write <= 1;
                    else byte_lanes <= byte_lanes | held_be;
                    for (i = 0; i < 4; i = i + 1) begin
                        if (held_be[i])
                            ram[(held_addr - 32'h80000000) >> 2][8*i +: 8]
                                <= held_data[8*i +: 8];
                    end
                end
            end
        end
    end
endmodule
