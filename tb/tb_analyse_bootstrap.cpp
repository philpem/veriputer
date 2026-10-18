// A running processor is analysed, reset while Analyse remains high, then
// bootstrapped by the real link receiver or held at ROM entry until pin drop.
#include "Vanalyse_bootstrap_dut.h"
#include "verilated.h"
#include "cpu_trace.h"
#include <filesystem>
#include <memory>
#include <fstream>
#include <iterator>
#include <vector>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cassert>
int main(int argc,char**argv){
 Verilated::commandArgs(argc,argv);if(argc<4)return 2;
 std::ifstream f(argv[1],std::ios::binary),g(argv[2],std::ios::binary);
 std::vector<unsigned char> initial((std::istreambuf_iterator<char>(f)),{}),boot((std::istreambuf_iterator<char>(g)),{});
 std::ifstream image_stream(std::string(argv[1])+".boot",std::ios::binary);
 std::vector<unsigned char> initial_stream((std::istreambuf_iterator<char>(image_stream)),{});
 if(!f || !g || !image_stream || initial.empty() || boot.empty() || boot.size()>255 ||
    initial_stream.empty() || initial_stream[0]<2 || initial_stream.size()<1u+initial_stream[0])return 2;
 // Keep complete initial setup and retained-state bootstrap traces beyond
 // TemporaryDirectory cleanup. Warm reset never installs another setup image.
 namespace fs=std::filesystem;
 const char* artifact_override=std::getenv("CPU_BOOT_ARTIFACT_DIR");
 fs::path artifact_base=artifact_override?fs::path(artifact_override):fs::current_path()/"sim/build/cpu-boot-traces";
 fs::create_directories(artifact_base);
 auto pattern=(artifact_base/"analyse-XXXXXX").string();
 std::vector<char> name(pattern.begin(),pattern.end());name.push_back('\0');
 char* made=::mkdtemp(name.data());if(!made)return 2;
 fs::path artifact_dir(made);
 fs::copy_file(argv[1],artifact_dir/"initial.bin");
 fs::copy_file(std::string(argv[1])+".boot",artifact_dir/"initial.btl");
 fs::copy_file(argv[2],artifact_dir/"rebootstrap.bin");
 std::ofstream metadata(artifact_dir/"options.txt");
 metadata<<"rom="<<argv[3]<<"\nmode="<<(argc>4?argv[4]:"default")<<"\n";
 metadata.close();if(!metadata)return 2;
 std::unique_ptr<FILE,int(*)(FILE*)> trace_file(fopen((artifact_dir/"trace.jsonl").string().c_str(),"w"),&fclose);
 if(!trace_file)return 2;
 fprintf(stderr,"CPU boot artifacts: %s\n",artifact_dir.string().c_str());
 CpuTrace observer;
 bool initial_boot_complete=false;
 bool rom=atoi(argv[3]);
 bool output_error=argc>4 && !strcmp(argv[4],"output_error");
 bool input_error=argc>4 && !strcmp(argv[4],"input_error");
 bool error_mode=output_error || input_error || (argc>4 && !strcmp(argv[4],"error"));
 Vanalyse_bootstrap_dut m;
 m.boot_iptr_i=0;m.boot_en_i=1;m.bootfromrom_i=0;m.analyse_i=0;m.errorin_i=0;m.eventreq_i=0;m.tick_i=0;
 m.link0_in_d_i=0;m.link1_in_d_i=0;m.link2_in_d_i=0;m.link3_in_d_i=0;
 m.link0_in_valid_i=0;m.link1_in_valid_i=0;m.link2_in_valid_i=0;m.link3_in_valid_i=0;
 m.link0_out_ack_i=0;m.link1_out_ack_i=0;m.link2_out_ack_i=0;m.link3_out_ack_i=0;
 unsigned dma_reads=0, dma_writes=0, input_acks=0;
 auto cycle=[&](){
  m.clk_i=0;m.eval();
  if(initial_boot_complete && !m.rst_i && m.debug_dma_read_o && m.debug_dma_ready_o) dma_reads++;
  if(initial_boot_complete && !m.rst_i && m.e_we_o && m.debug_dma_ready_o) {
   if(input_error) {
    assert(m.e_waddr_o==0x80000c00u+dma_writes);
    assert(m.e_wdata_o==((0x50u+dma_writes)<<(8*dma_writes)));
   }
   dma_writes++;
  }
  if(initial_boot_complete && input_error && m.link0_in_ack_o) {
   input_acks++;m.link0_in_valid_i=0;m.eventreq_i=1;
  }
  m.clk_i=1;m.eval();m.clk_i=0;m.eval();
  if(!m.rst_i){
   observer.sample_writes(m);
   if(m.trace_valid_o){observer.emit(trace_file.get(),m);if(fflush(trace_file.get())||ferror(trace_file.get()))std::abort();}
  }
 };
 m.clk_i=0;m.rst_i=1;cycle();m.rst_i=0;
 // Initial software setup arrives on Link3, leaving Link0 free for the DMA
 // scenarios and the later raw count-load which must retain Analyse A/B.
 size_t sent=0;
 for(unsigned guard=0;guard<100000;guard++){
  m.link3_in_valid_i=sent<initial_stream.size();
  m.link3_in_d_i=sent<initial_stream.size()?initial_stream[sent]:0;
  m.eval();bool accepted=m.link3_in_valid_i&&m.link3_in_ack_o;
  cycle();if(accepted)++sent;
  if(m.trace_valid_o && m.trace_fn_o==0 && m.trace_pc_o>=0x80000f00u && m.trace_pc_o<0x80000fc0u){
   if(sent!=initial_stream.size() || m.trace_a_o || m.trace_b_o || m.trace_c_o ||
      m.trace_wptr_o!=0x80001000u || m.debug_head0_o!=0x80000b00u || m.debug_head1_o!=0x80000b80u)return 25;
   initial_boot_complete=true;m.link3_in_valid_i=0;m.eval();break;
  }
  if(m.error_o)return 26;
 }
 if(!initial_boot_complete)return 27;
 bool raised=false;
 for(int c=0;c<3000;c++){
  cycle();
  if(initial_boot_complete&&m.trace_valid_o&&m.trace_pc_o>=0x80000070u&&m.trace_pc_o<0x80000070u+initial.size()&&m.trace_fn_o==15&&m.trace_op_o==0xb3){if(!error_mode)m.analyse_i=1;raised=true;}
  if(input_error && raised && !input_acks) {m.link0_in_valid_i=1;m.link0_in_d_i=0x50;}
  if(output_error && m.link0_out_valid_o) m.eventreq_i=1;
  if(raised&&m.halted_o)break;
 }
 if(!raised||!m.halted_o){fprintf(stderr,"state=%u raised=%d analyse=%d\n",m.debug_state_o,raised,m.analyse_i);return 3;}
 printf("HALT %08x %08x\n",m.debug_i_o,m.debug_w_o);
 if(input_error) {
  if(input_acks!=1 || dma_writes!=1 || !(m.debug_status_o & 0x80000000u)) return 20;
  for(unsigned b=1;b<3;b++) {
   m.link0_in_valid_i=1;m.link0_in_d_i=0x50+b;
   int n=0;
   while(input_acks<=b && n++<3000) { cycle(); if(m.trace_valid_o) return 21; }
   if(n>=3000) return 22;
   m.link0_in_valid_i=0;cycle();
  }
  for(int c=0;c<20;c++) {cycle();if(m.trace_valid_o)return 23;}
  printf("INPUT_ERROR %u %u\n",dma_writes,input_acks);
  return dma_writes==3 && input_acks==3 ? 0 : 24;
 }
 if(output_error) {
  // The high-priority controller halted CPU while the low sender's first
  // byte awaited ACK. Every later byte must be fetched and transmitted.
  if(!m.link0_out_valid_o || m.link0_out_d_o!=0x41 || !(m.debug_status_o & 0x80000000u)) {fprintf(stderr,"out=%u byte=%x error=%u status=%x reads=%u\n",m.link0_out_valid_o,m.link0_out_d_o,m.error_o,m.debug_status_o,dma_reads);return 12;}
  for(int c=0;c<20;c++) { cycle(); if(m.trace_valid_o || !m.link0_out_valid_o || m.link0_out_d_o!=0x41) return 13; }
  unsigned acks=0;
  for(unsigned b=0;b<3;b++) {
   int n=0;
   while(!m.link0_out_valid_o && n++<3000) { cycle(); if(m.trace_valid_o) return 14; }
   if(n>=3000 || m.link0_out_d_o!=0x41+b) return 15;
   for(int c=0;c<7;c++) { cycle(); if(m.trace_valid_o || !m.link0_out_valid_o || m.link0_out_d_o!=0x41+b) return 16; }
   m.link0_out_ack_i=1; cycle(); acks++; m.link0_out_ack_i=0; cycle();
   if(m.trace_valid_o) return 17;
  }
  for(int c=0;c<20;c++) { cycle(); if(m.trace_valid_o || m.link0_out_valid_o) return 18; }
  printf("OUTPUT_ERROR %u %u\n",dma_reads,acks);
  return dma_reads==3 && acks==3 ? 0 : 19;
 }

 if(argc>4 && !strcmp(argv[4],"input")) {
  // An outstanding three-byte input must continue after Analyse halts CPU.
  unsigned writes=0, acks=0;
  for(unsigned b=0;b<3;b++) {
   m.link0_in_d_i=0x50+b; m.link0_in_valid_i=1; m.eval();
   bool ack=false;
   for(int c=0;c<3000;c++) {
    m.clk_i=0; m.eval();
    if(m.e_we_o && m.debug_dma_ready_o) writes++;
    if(m.link0_in_ack_o) { acks++; ack=true; }
    cycle();
    if(ack) break;
   }
   if(!ack) { fprintf(stderr,"halted input stalled: writes=%u acks=%u\n",writes,acks); return 10; }
   m.link0_in_valid_i=0; cycle();
  }
  printf("INPUT %u %u\n",writes,acks);
  return writes==3 && acks==3 ? 0 : 11;
 }

 observer.writes.clear();
 m.analyse_i=1;m.bootfromrom_i=rom;m.boot_en_i=!rom;m.rst_i=1;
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
