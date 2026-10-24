#include "Vlink_engine_dut.h"
#include <cassert>
#include <initializer_list>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
static void tick(Vlink_engine_dut &d) { d.clk_i=0; d.eval(); d.clk_i=1; d.eval(); }
// Drive the real register bus, boot protocol and DMA byte lane. No private
// engine state or storage is inspected or modified by this scoreboard.
using Bank = std::array<uint32_t, 8>;
static uint32_t merge_bytes(uint32_t old, uint32_t data, unsigned mask) {
 for(unsigned lane=0;lane<4;lane++)
  if(mask & (1u<<lane)) old=(old & ~(255u<<(8*lane))) | (data & (255u<<(8*lane)));
 return old;
}
static void check_bank(Vlink_engine_dut &d, const Bank &expected) {
 for(unsigned word=0;word<8;word++) {
  d.reg_hc_i=word; d.eval();
  if(d.reg_rdata_o!=expected[word]) {
   std::fprintf(stderr,"bank word%u: got %08x expected %08x\n",word,
                unsigned(d.reg_rdata_o),unsigned(expected[word]));
   std::abort();
  }
 }
}
static void reset_control(Vlink_engine_dut &d) {
 d.reg_valid_i=0; d.cmd_valid_i=0; d.link0_in_valid_i=0;
 d.step_i=0; d.boot_en_i=0; d.boot_rearm_i=0;
 d.rst_i=1; tick(d); d.rst_i=0; d.eval();
}
static void seed_bank(Vlink_engine_dut &d, Bank &expected) {
 for(unsigned word=0;word<8;word++) {
  expected[word]=0x20304050u ^ (0x01020408u*word);
  d.reg_valid_i=1; d.reg_wr_i=1; d.reg_wbe_i=15;
  d.reg_hc_i=word; d.reg_wdata_i=expected[word]; tick(d);
 }
 d.reg_valid_i=0;
}
static void boot_byte(Vlink_engine_dut &d, unsigned byte) {
 d.link0_in_d_i=byte; d.link0_in_valid_i=1;
 for(unsigned n=0;n<100;n++) {
  d.eval();
  if(d.link0_in_ack_o) {
   tick(d); d.link0_in_valid_i=0; d.eval(); return;
  }
  tick(d);
 }
 std::fprintf(stderr,"boot byte timed out\n"); std::abort();
}
static void bank_priority(Vlink_engine_dut &d) {
 Bank expected; expected.fill(0x80000000u);
 d.boot_en_i=0; d.cmd_valid_i=0; d.reg_valid_i=0;
 d.link0_in_valid_i=0; d.step_i=0; d.analyse_i=0; d.eval();
 check_bank(d,expected); // Every rendezvous word starts at NotProcess.p.
 reset_control(d); check_bank(d,expected);
 // Unlike engine control, the link-word bank is deliberately not reset.
 // CPU writes still occur on a reset edge; check every mask and address.
 for(unsigned word=0;word<8;word++) for(unsigned mask=0;mask<16;mask++) {
  const uint32_t data=0xa57239c6u ^ (0x01020304u*mask);
  d.rst_i=1; d.reg_valid_i=1; d.reg_wr_i=1; d.reg_hc_i=word;
  d.reg_wbe_i=mask; d.reg_wdata_i=data;
  expected[word]=merge_bytes(expected[word],data,mask); tick(d);
  d.reg_valid_i=0; d.rst_i=0; check_bank(d,expected);
  reset_control(d); check_bank(d,expected);
 }
 const uint32_t cpu_data=0xc6a592e3u, boot_data=0x5b7d1f39u;
 // CPU priority is per byte, even when the boot and CPU addresses differ.
 // Non-overlapping lanes must reach independent words on the same edge.
 for(unsigned target=0;target<8;target++)
  for(unsigned different=0;different<2;different++)
   for(unsigned mask=0;mask<16;mask++) {
    reset_control(d); seed_bank(d,expected);
    d.boot_en_i=1; tick(d); tick(d);
    boot_byte(d,0);
    const uint32_t address=0x80000000u+4*target;
    for(unsigned lane=0;lane<4;lane++) boot_byte(d,(address>>(8*lane))&255);
    for(unsigned lane=0;lane<4;lane++) boot_byte(d,(boot_data>>(8*lane))&255);
    // The fourth data-byte ACK completes the frame. The following edge
    // commits the poke, so overlap its write with this public CPU write.
    const unsigned cpu_target=different ? (target+3)%8 : target;
    d.reg_valid_i=1; d.reg_wr_i=1; d.reg_hc_i=cpu_target;
    d.reg_wbe_i=mask; d.reg_wdata_i=cpu_data;
    expected[target]=merge_bytes(expected[target],boot_data,15u^mask);
    expected[cpu_target]=merge_bytes(expected[cpu_target],cpu_data,mask);
    // Also sample a live boot write on control-reset edges. Storage must
    // retain that accepted write even though receiver control resets.
    d.rst_i=mask&1u; tick(d); d.rst_i=0;
    d.reg_valid_i=0; check_bank(d,expected);
   }
 // DMA writes exactly one byte. Observe its public input ACK before the
 // retirement edge, then overlap a CPU write at that edge. CPU priority
 // suppresses an overlapping DMA lane regardless of the two word addresses.
 for(unsigned target=0;target<8;target++)
  for(unsigned lane=0;lane<4;lane++)
   for(unsigned different=0;different<2;different++)
    for(unsigned mask=0;mask<16;mask++) {
     reset_control(d); seed_bank(d,expected);
     d.cmd_valid_i=1; d.cmd_hc_i=4; d.cmd_op_i=1;
     d.cmd_ptr_i=0x80000000u+4*target+lane; d.cmd_cnt_i=1;
     tick(d); d.cmd_valid_i=0; d.step_i=1;
     const unsigned byte=0x80u+4*target+lane;
     d.link0_in_valid_i=1; d.link0_in_d_i=byte;
     unsigned waits=0;
     while(true) {
      d.eval(); if(d.link0_in_ack_o) break;
      if(++waits>100) { std::fprintf(stderr,"DMA ACK timed out\n"); std::abort(); }
      tick(d);
     }
     const unsigned cpu_target=different ? (target+3)%8 : target;
     d.reg_valid_i=1; d.reg_wr_i=1; d.reg_hc_i=cpu_target;
     d.reg_wbe_i=mask; d.reg_wdata_i=cpu_data;
     if(!(mask & (1u<<lane)))
      expected[target]=merge_bytes(expected[target],byte<<(8*lane),1u<<lane);
     expected[cpu_target]=merge_bytes(expected[cpu_target],cpu_data,mask);
     // A pending DMA write, like the CPU and boot bank ports, is not
     // suppressed by a simultaneous control reset.
     d.rst_i=mask&1u; tick(d); d.rst_i=0;
     d.reg_valid_i=0; d.link0_in_valid_i=0; d.step_i=0;
     check_bank(d,expected);
    }
 std::puts("link word bank priority/init/reset PASS");
}
int main(int argc, char **argv) {
 bool lanes = argc < 2 || argv[1][0]=='l';
 bool completion = argc < 2 || argv[1][0]=='c';
 Vlink_engine_dut d;
 if(argc>1 && argv[1][0]=='b') { bank_priority(d); return 0; }
 d.analyse_i=0; d.rst_i=1; tick(d); d.rst_i=0;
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
