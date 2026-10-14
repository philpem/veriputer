#include "Vlink_engine_dut.h"
#include <cassert>
#include <initializer_list>
static void tick(Vlink_engine_dut &d) { d.clk_i=0; d.eval(); d.clk_i=1; d.eval(); }
int main(int argc, char **argv) {
 bool lanes = argc < 2 || argv[1][0]=='l';
 bool completion = argc < 2 || argv[1][0]=='c';
 Vlink_engine_dut d; d.analyse_i=0; d.rst_i=1; tick(d); d.rst_i=0;
 if(argc>1 && argv[1][0]=='a') {
 // T425 3.8: stop admitting output reads from Analyse assertion, keep
 // already-issued memory and wire transactions, and continue inputs.
 d.cmd_valid_i=1; d.cmd_hc_i=0; d.cmd_op_i=1; d.cmd_ptr_i=0x80000100; d.cmd_cnt_i=3; tick(d); d.cmd_valid_i=0;
 d.step_i=1; tick(d); assert(d.mem_req_o && !d.mem_wr_o);
 d.analyse_i=1;
 for(int n=0;n<5;n++) { tick(d); assert(d.mem_req_o && d.mem_addr_o==0x80000100); }
 d.mem_ready_i=1; d.mem_rdata_i=0x42; tick(d); d.mem_ready_i=0;
 assert(d.link0_out_valid_o && d.link0_out_d_o==0x42);
 for(int n=0;n<5;n++) { tick(d); assert(d.link0_out_valid_o && !d.mem_req_o); }
 d.link0_out_ack_i=1; tick(d); d.link0_out_ack_i=0;
 for(int n=0;n<5;n++) { tick(d); assert(!d.mem_req_o); }
 d.cmd_valid_i=1; d.cmd_hc_i=4; d.cmd_op_i=1; d.cmd_ptr_i=0x80000200; d.cmd_cnt_i=1; tick(d); d.cmd_valid_i=0;
 d.link0_in_valid_i=1; d.link0_in_d_i=0x5a; tick(d); d.link0_in_valid_i=0;
 assert(d.mem_req_o && d.mem_wr_o && d.mem_addr_o==0x80000200);
 for(int n=0;n<5;n++) { tick(d); assert(d.mem_req_o && !d.link0_in_ack_o); }
 d.mem_ready_i=1; d.eval(); assert(d.link0_in_ack_o); tick(d); d.mem_ready_i=0;
 assert(d.pend0_valid_o && d.pend0_hc_o==4);
 // Reset cancels the residual output request and retained input event.
 d.rst_i=1; tick(d); d.rst_i=0; d.analyse_i=0;
 for(int n=0;n<5;n++) { tick(d); assert(!d.mem_req_o && !d.link0_out_valid_o && !d.pend0_valid_o); }
 return 0;
 }
 if(lanes) for(unsigned lane=0;lane<4;lane++) {
  d.reg_valid_i=1; d.reg_wr_i=1; d.reg_hc_i=0; d.reg_wbe_i=15; d.reg_wdata_i=0x12345678; tick(d);
  d.reg_wbe_i=1<<lane; d.reg_wdata_i=0xaaaaaaaa; tick(d);
  assert(d.reg_rdata_o==((0x12345678u & ~(255u<<(8*lane))) | (0xaau<<(8*lane))));
  d.reg_wbe_i=15; d.reg_wdata_i=0x12345678; tick(d); d.reg_valid_i=0;
  d.cmd_valid_i=1; d.cmd_hc_i=4; d.cmd_op_i=1; d.cmd_ptr_i=0x80000000+lane; d.cmd_cnt_i=1; tick(d); d.cmd_valid_i=0;
  d.link0_in_valid_i=1; d.link0_in_d_i=0x5a; d.step_i=1; tick(d); d.link0_in_valid_i=0;
  tick(d); tick(d); d.step_i=0;
  assert(d.reg_rdata_o==((0x12345678u & ~(255u<<(8*lane))) | (0x5au<<(8*lane))));
  assert(d.pend0_valid_o && d.pend0_hc_o==4);
  d.cmd_valid_i=1; d.cmd_op_i=5; tick(d); d.cmd_valid_i=0; tick(d);
 }
 if(completion) {
 // External read ready arrives after pumping stops: retire exactly once.
 d.cmd_valid_i=1; d.cmd_hc_i=0; d.cmd_op_i=1; d.cmd_ptr_i=0x80000103; d.cmd_cnt_i=1; tick(d); d.cmd_valid_i=0;
 d.step_i=1; tick(d); d.step_i=0;
 for(int n=0;n<5;n++) { tick(d); assert(d.mem_req_o && d.mem_addr_o==0x80000103); }
 d.mem_ready_i=1; d.mem_rdata_i=0xcd000000; tick(d); d.mem_ready_i=0;
 assert(d.link0_out_valid_o && d.link0_out_d_o==0xcd); assert(!d.mem_req_o);
 d.link0_out_ack_i=1; tick(d); d.link0_out_ack_i=0; tick(d); assert(!d.link0_out_valid_o);
 d.step_i=1; tick(d); assert(d.pend0_valid_o);
 }
 return 0;
}
