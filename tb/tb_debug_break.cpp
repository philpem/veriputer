// TN61 section 5 scoreboard: expected context comes from the loaded bank,
// never from a golden trace. Backend response stalls leave requests pending.
#include "Vt425_top.h"
#include "Vt425_top__Syms.h"
#include "Vt425_top___024root.h"
#include "verilated.h"
#include "parallel_boot.h"
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <vector>
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); return 2; } } while(0)
int main(int argc,char **argv) {
  Verilated::commandArgs(argc,argv); CHECK(argc==7 || argc==8);
  bool external=argc==8; unsigned delay=external?atoi(argv[7]):0;
  unsigned pri=atoi(argv[2]), next=strtoul(argv[3],nullptr,0), handler=strtoul(argv[4],nullptr,0);
  unsigned final_pc=strtoul(argv[5],nullptr,0), stall=atoi(argv[6]);
  // The only host-owned memory is this external RAM model. Its power-on
  // contents are zero; code and bank values arrive through the real link.
  std::vector<unsigned char> bytes(4096, 0);
  Vt425_top d;
  ParallelBoot boot;
  bool bus_pending=false; unsigned bus_wait=0, bus_addr=0, bus_data=0, bus_be=0;
  bool bus_write=false, measuring=false, bus_completed=false;
  unsigned bank_reads=0,bank_writes=0,stalled=0;
  unsigned base=0x80000070+8*pri;
  auto drive_bus = [&]() {
    if (!external || d.rst_i) return;
    d.ext_mem_ready_i=0;
    if (!d.ext_mem_req_o) bus_completed=false;
    if (!bus_pending && !bus_completed && d.ext_mem_req_o) {
      bus_pending=true; bus_wait=delay; bus_addr=d.ext_mem_addr_o;
      bus_data=d.ext_mem_wdata_o;bus_be=d.ext_mem_wbe_o;bus_write=d.ext_mem_wr_o;
    }
    if (bus_pending) {
      if (!d.ext_mem_req_o || d.ext_mem_addr_o != bus_addr ||
          d.ext_mem_wr_o != bus_write || d.ext_mem_wbe_o != bus_be ||
          d.ext_mem_wdata_o != bus_data) throw std::runtime_error("unstable native debug request");
      if (bus_wait) {
        --bus_wait;
        if (measuring && bus_addr >= 0x80000070u && bus_addr <= 0x8000007cu) ++stalled;
      } else {
        d.ext_mem_ready_i=1;
        unsigned idx=(bus_addr & ~3u)-0x80000000u, word=0;
        if(idx+4<=bytes.size()) for(unsigned j=0;j<4;j++)word|=unsigned(bytes[idx+j])<<(8*j);
        d.ext_mem_rdata_i=word;
      }
    }
    d.eval();
  };
  auto edge=[&]() {
    const bool complete=external && bus_pending && d.ext_mem_ready_i;
    d.clk_i=1;d.eval();d.clk_i=0;d.eval();
    if(!d.rst_i)boot.observe(d);
    if(complete) {
      if(measuring && bus_addr>=0x80000070u && bus_addr<=0x8000007cu) {
        if(bus_addr!=base && bus_addr!=base+4)throw std::runtime_error("wrong debug bank");
        if(bus_write)++bank_writes;else ++bank_reads;
      }
      if(bus_write) {
        unsigned idx=(bus_addr & ~3u)-0x80000000u;
        if(idx+4>bytes.size())throw std::runtime_error("external debug write outside RAM");
        for(unsigned j=0;j<4;j++)if(bus_be&(1u<<j))bytes[idx+j]=(bus_data>>(8*j))&255;
      }
      bus_pending=false;bus_completed=true;d.ext_mem_ready_i=0;
    }
    d.eval();if(!measuring)drive_bus();
  };
  CHECK(stall==0); // Response waits are supplied by the native RAM backend.
  boot.load(argv[1]);d.rst_i=1;boot.reset_inputs(d);d.eval();edge();
  d.rst_i=0;d.eval();drive_bus();
  boot.run(d,edge,0x80000800u);
  auto *r=d.rootp->t425_top;
  bool ready=false;
  for(unsigned guard=0;guard<10000;guard++) {
    r=d.rootp->t425_top;
    if(r->core__DOT__state==1 && r->core__DOT__body_en &&
       r->core__DOT__dec_op_ok && r->core__DOT__pc_now==0x80000080u) {
      ready=true;break;
    }
    edge();CHECK(!d.error_o);
  }
  CHECK(ready);
  CHECK(r->core__DOT__wdesc==(0x80000800u|pri));
  CHECK(r->core__DOT__areg==0x11223344u && r->core__DOT__breg==0x55667788u &&
        r->core__DOT__creg==0x99aabbccu);
  measuring=true;
  unsigned swaps=0,writes=0;bool pending=false;unsigned begin=0,pc=0,fn=0,op=0;
  for(unsigned t=0;t<2000;t++){
    d.eval();drive_bus();r=d.rootp->t425_top;
    unsigned state=r->core__DOT__state;
    if(state==1&&r->core__DOT__body_en&&r->core__DOT__dec_op_ok){
      unsigned df=r->core__DOT__dfn;
      printf("ACCEPT %u %u %u %u\n",t,r->core__DOT__pc_now,df,r->core__DOT__op_now);
      if(df!=2&&df!=6){CHECK(!pending);pending=true;begin=t;pc=r->core__DOT__pc_now;fn=df;op=r->core__DOT__op_now;}
    }
    edge();
    if(d.wr_valid_o){
      CHECK(writes<4);unsigned n=writes/2;
      CHECK(d.wr_addr_o==base+4*(writes%2));
      CHECK(d.wr_data_o==(writes%2?(n?handler+2:next):(n?0x80000900u:0x80000800u)));
      writes++;
    }
    if(d.trace_valid_o){CHECK(pending);pending=false;
      printf("EXEC %u %u %u %u %u\n",begin,t,pc,fn,op);
      if((fn==0&&op==0&&writes)||(fn==15&&op==0xb1)){
        CHECK(d.trace_a_o==0x11223344&&d.trace_b_o==0x55667788&&d.trace_c_o==0x99aabbcc);
        CHECK(d.trace_wptr_o==(swaps?0x80000800u:0x80000900u));
        CHECK((r->core__DOT__wdesc&1)==pri);swaps++;
      }
      if(pc==final_pc){CHECK(swaps==2&&writes==4);CHECK(d.trace_a_o==7);if(external && delay)CHECK(stalled>=4*delay);
        if(external){
          CHECK(bank_reads==4&&bank_writes==4);CHECK(!bus_pending);
          for(unsigned word=0;word<2;word++){
            unsigned value=0;unsigned idx=base-0x80000000u+4*word;
            for(unsigned j=0;j<4;j++)value|=unsigned(bytes[idx+j])<<(8*j);
            CHECK(value==(word?handler+2:0x80000900u));
          }
          printf("NATIVE_BUS_OK reads=%u writes=%u delay=%u\n",bank_reads,bank_writes,delay);}
        printf("ROUNDTRIP_OK stalls=%u\n",stalled);return 0;}
    }
    CHECK(!d.error_o);
  }
  CHECK(false);
}
