// A running processor is analysed, reset while Analyse remains high, then
// bootstrapped by the real link receiver or held at ROM entry until pin drop.
#include "Vanalyse_bootstrap_dut.h"
#include "verilated.h"
#include <fstream>
#include <iterator>
#include <vector>
#include <cstdio>
#include <cstdlib>
int main(int argc,char**argv){
 Verilated::commandArgs(argc,argv);if(argc<4)return 2;
 std::ifstream f(argv[1],std::ios::binary),g(argv[2],std::ios::binary);
 std::vector<unsigned char> initial((std::istreambuf_iterator<char>(f)),{}),boot((std::istreambuf_iterator<char>(g)),{});
 bool rom=atoi(argv[3]);Vanalyse_bootstrap_dut m;
 m.boot_iptr_i=0x80000070;m.boot_en_i=0;m.bootfromrom_i=0;m.analyse_i=0;m.errorin_i=0;m.eventreq_i=0;m.tick_i=0;
 m.link0_in_valid_i=0;m.link1_in_valid_i=0;m.link2_in_valid_i=0;m.link3_in_valid_i=0;
 m.link0_out_ack_i=0;m.link1_out_ack_i=0;m.link2_out_ack_i=0;m.link3_out_ack_i=0;
 auto cycle=[&](){m.clk_i=0;m.eval();m.clk_i=1;m.eval();m.clk_i=0;m.eval();};
 m.rst_i=1;m.load_en_i=0;cycle();
 auto load=[&](uint32_t a,uint32_t d){m.load_en_i=1;m.load_widx_i=(a/4)&1023;m.load_data_i=d;cycle();};
 // Deliberately non-empty, inert timer heads. Reset must retain these words.
 load(0x80000024,0x80000b00);load(0x80000028,0x80000b80);
 for(size_t i=0;i<initial.size();i+=4){uint32_t d=0;for(size_t j=0;j<4&&i+j<initial.size();j++)d|=uint32_t(initial[i+j])<<(8*j);load(0x80000070+i,d);}
 m.load_en_i=0;m.rst_i=0;
 bool raised=false;
 for(int c=0;c<3000;c++){
  cycle();
  if(m.trace_valid_o&&m.trace_fn_o==15&&m.trace_op_o==0xb3){m.analyse_i=1;raised=true;}
  if(raised&&m.halted_o)break;
 }
 if(!raised||!m.halted_o)return 3;
 printf("HALT %08x %08x\n",m.debug_i_o,m.debug_w_o);
 m.bootfromrom_i=rom;m.boot_en_i=!rom;m.rst_i=1;
 for(int c=0;c<6;c++)cycle(); // repeated reset must not overwrite snapshots
 m.rst_i=0;
 for(int c=0;c<100;c++){
  cycle();
  if(m.trace_valid_o)return 4;
  if(rom&&m.debug_fetch_o)return 6;
 }
 printf("RESET %08x %08x %08x %08x %x %d %d %d %08x %08x\n",m.debug_a_o,m.debug_b_o,m.debug_w_o,m.debug_i_o,m.debug_status_o,m.debug_j0_o,m.debug_alarm0_o,m.debug_alarm1_o,m.debug_head0_o,m.debug_head1_o);
 if(rom){
  m.analyse_i=0;bool fetched=false;
  for(int c=0;c<100;c++){cycle();fetched|=m.debug_fetch_o;}
  printf("ROM_RELEASE %d\n",fetched);return fetched?0:7;
 }
 // Link bootstrap is allowed while Analyse is still asserted.
 auto send=[&](unsigned char b){m.link0_in_d_i=b;m.link0_in_valid_i=1;m.eval();int n=0;while(!m.link0_in_ack_o&&n++<3000)cycle();if(n>=3000)return false;cycle();m.link0_in_valid_i=0;m.eval();cycle();return true;};
 if(!send(boot.size()))return 8;
 for(auto b:boot)if(!send(b))return 9;
 for(int c=0;c<3000;c++){
  cycle();
  if(m.trace_valid_o){printf("BOOT %08x %x %x %08x %08x %08x %08x\n",m.trace_pc_o,m.trace_fn_o,m.trace_op_o,m.trace_a_o,m.trace_b_o,m.trace_c_o,m.trace_wptr_o);break;}
 }
 m.analyse_i=0;
 for(int c=0;c<3000;c++){cycle();if(m.trace_valid_o)printf("T %x %x %08x %08x %08x\n",m.trace_fn_o,m.trace_op_o,m.trace_a_o,m.debug_head0_o,m.debug_head1_o);}
 return 0;
}
