#include "Vlink_port_dut.h"
#include <cassert>
#include <initializer_list>
static void tick(Vlink_port_dut &d) { d.clk_i=0; d.eval(); d.clk_i=1; d.eval(); }
static void command(Vlink_port_dut &d, int op, bool out, unsigned ptr=0, unsigned cnt=1) {
 d.cmd_valid_i=1; d.cmd_op_i=op; d.cmd_out_i=out; d.cmd_ptr_i=ptr; d.cmd_cnt_i=cnt; tick(d); d.cmd_valid_i=0;
}
int main(int argc, char **argv) {
 bool overlap=argc<2 || argv[1][0]=='o';
 bool event=argc<2 || argv[1][0]=='e';
 bool pump=argc>2;
 Vlink_port_dut d;
 if(overlap) for (int op : {1,3,4}) {
  d.rst_i=1; tick(d); d.rst_i=0;
  command(d,1,true,0x103,1);
  d.send_start_i=1; tick(d); d.send_start_i=0;
  // An overlapping token must not mutate the captured DMA identity.
  command(d,op,true,0x200,2); assert(!d.cmd_done_o);
  for(int n=0;n<4;n++) tick(d);
  assert(d.send_ptr_o==0x103);
  d.step_i=pump; d.ram_rdata_i=0xab000000; d.send_grant_i=1; tick(d); d.send_grant_i=0;
  assert(d.out_valid_o && d.out_d_o==0xab);
  tick(d); assert(d.cmd_done_o);
  if(op==1) assert(d.send_ptr_o==0x200);
  if(op==4) assert(!d.out_valid_o);
 }
 if(overlap) for (int op : {1,3,4}) {
  d.rst_i=1; tick(d); d.rst_i=0;
  command(d,1,false,0x101,1);
  d.step_i=1; d.in_valid_i=1; d.in_d_i=0x5a; tick(d); d.in_valid_i=0; d.step_i=0;
  d.cons_start_i=1; tick(d); d.cons_start_i=0;
  command(d,op,false,0x204,2); assert(!d.cmd_done_o);
  d.step_i=pump; d.cons_grant_i=1; d.eval(); assert(d.in_ack_o); tick(d); d.cons_grant_i=0;
  assert(d.in_evt_valid_o && d.in_evt_o==1); assert(!d.rx_busy_o);
  tick(d); assert(d.cmd_done_o);
  if(op==1) assert(d.cons_waddr_o==0x204);
  if(op==3) assert(d.cmd_reply_o==3);
  if(op==4) assert(!d.in_evt_valid_o);
 }
 if(overlap) {
 // LinkInData precedes FromProcessor in LinkIn's PRI ALT: status sees
 // the newly latched byte, and its synchronous reply is delayed one clock.
 d.rst_i=1; tick(d); d.rst_i=0; d.step_i=1;
 d.in_valid_i=1; d.in_d_i=0x42;
 command(d,3,false); assert(!d.cmd_done_o);
 d.in_valid_i=0; tick(d); assert(d.cmd_done_o && d.cmd_reply_o==2);
 // A CPU reset wins over selecting a new transport SKIP guard.
 d.rst_i=1; tick(d); d.rst_i=0; d.step_i=0;
 command(d,1,true,0x100,1);
 d.cmd_valid_i=1; d.cmd_out_i=1; d.cmd_op_i=4; d.eval();
 assert(!d.send_req_o); tick(d); d.cmd_valid_i=0;
 }
 if(event) {
 // Pending Ready waits for AckReady rather than re-entering its guard.
 d.rst_i=1; tick(d); d.rst_i=0; d.step_i=1;
 d.in_valid_i=1; tick(d); d.in_valid_i=0;
 command(d,2,false); tick(d);
 assert(d.in_evt_valid_o && d.in_evt_o==2 && !d.active_o);
 // A repeated enable may arm the next guard, but cannot re-enter the
 // transport until the previous Ready interaction has been acknowledged.
 command(d,2,false); assert(d.in_evt_valid_o && !d.active_o);
 for(int n=0;n<3;n++) { tick(d); assert(d.in_evt_valid_o && !d.active_o); }
 command(d,6,false); assert(!d.in_evt_valid_o && d.rx_busy_o);
 }
 // A retained loser remains buffered while boot owns the lanes.
 d.rst_i=1; tick(d); d.rst_i=0; d.step_i=1;
 d.boot_ret_valid_i=1; d.boot_ret_d_i=0x77; tick(d); d.boot_ret_valid_i=0;
 d.boot_active_i=1; tick(d); assert(d.rx_busy_o);
 return 0;
}
