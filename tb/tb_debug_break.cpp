// TN61 section 5 scoreboard: expected context comes from the loaded bank,
// never from a golden trace. Backend response stalls leave requests pending.
#include "Vt425_top.h"
#include "Vt425_top__Syms.h"
#include "Vt425_top___024root.h"
#include "verilated.h"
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
  std::ifstream f(argv[1],std::ios::binary);
  std::vector<unsigned char> bytes((std::istreambuf_iterator<char>(f)),{});
  Vt425_top d; d.memory_init_hold_i=0; d.rst_i=1; d.boot_iptr_i=0x80000080;
  auto edge=[&](){d.clk_i=1;d.eval();d.clk_i=0;d.eval();}; d.eval();edge();
  for(unsigned i=0;i<bytes.size();i+=4){unsigned w=0;for(unsigned j=0;j<4&&i+j<bytes.size();j++)w|=unsigned(bytes[i+j])<<(8*j);
    d.load_en_i=1;d.load_widx_i=(0x80000000+i)/4;d.load_data_i=w;edge();}
  d.load_en_i=0;d.rst_i=0;d.eval();auto *r=d.rootp->t425_top;
  r->core__DOT__wdesc=0x80000800|pri;r->core__DOT__areg=0x11223344;r->core__DOT__breg=0x55667788;r->core__DOT__creg=0x99aabbcc;d.eval();
  unsigned swaps=0,writes=0,hold=0;bool pending=false;unsigned begin=0,pc=0,fn=0,op=0;
  bool bus_pending=false; unsigned bus_wait=0, bus_addr=0, bus_data=0, bus_be=0; bool bus_write=false;
  unsigned bank_reads=0,bank_writes=0;
  unsigned last_state=999,stalled=0; unsigned base=0x80000070+8*pri;
  for(unsigned t=0;t<2000;t++){
    d.eval();r=d.rootp->t425_top;
    if(external){
      d.ext_mem_ready_i=0;
      if(!bus_pending && d.ext_mem_req_o){
        bus_pending=true;bus_wait=delay;bus_addr=d.ext_mem_addr_o;
        bus_data=d.ext_mem_wdata_o;bus_be=d.ext_mem_wbe_o;bus_write=d.ext_mem_wr_o;
      }
      if(bus_pending){
        CHECK(d.ext_mem_req_o);CHECK(d.ext_mem_addr_o==bus_addr);
        CHECK(d.ext_mem_wr_o==bus_write);CHECK(d.ext_mem_wbe_o==bus_be);
        CHECK(d.ext_mem_wdata_o==bus_data);
        if(bus_wait)bus_wait--;else{
          d.ext_mem_ready_i=1;unsigned idx=bus_addr-0x80000000u;unsigned word=0;
          if(idx+4<=bytes.size())for(unsigned j=0;j<4;j++)word|=unsigned(bytes[idx+j])<<(8*j);
          d.ext_mem_rdata_i=word;
        }
      }
      d.eval();
    }
    unsigned state=r->core__DOT__state;
    if(stall && state>=85&&state<=88 && state!=last_state){hold=stall;last_state=state;}
    if(hold && r->core__DOT__mem_busy && !r->core__DOT__mem_pf && r->core__DOT__ready_xfer){if(r->core__DOT__mem_xpf && !r->core__DOT__mem_xwr) r->bram->b_pend=0; else r->bram->a_pend=0;d.eval();hold--;stalled++;CHECK(!r->core__DOT__ready_xfer);}
    if(state==1&&r->core__DOT__body_en&&r->core__DOT__dec_op_ok){
      unsigned df=r->core__DOT__dfn;
      printf("ACCEPT %u %u %u %u\n",t,r->core__DOT__pc_now,df,r->core__DOT__op_now);
      if(df!=2&&df!=6){CHECK(!pending);pending=true;begin=t;pc=r->core__DOT__pc_now;fn=df;op=r->core__DOT__op_now;}
    }
    bool bus_complete=external && bus_pending && d.ext_mem_ready_i;
    edge();
    if(bus_complete){
      if(bus_addr>=0x80000070u && bus_addr<=0x8000007cu){
        CHECK(bus_addr==base || bus_addr==base+4);
        if(bus_write)bank_writes++;else bank_reads++;
      }
      if(bus_write){
        unsigned idx=bus_addr-0x80000000u;CHECK(idx+4<=bytes.size());
        for(unsigned j=0;j<4;j++)if(bus_be&(1u<<j))bytes[idx+j]=(bus_data>>(8*j))&255;
      }
      bus_pending=false;d.ext_mem_ready_i=0;d.eval();
    }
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
      if(pc==final_pc){CHECK(swaps==2&&writes==4);CHECK(d.trace_a_o==7);if(stall)CHECK(stalled>=4*stall);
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
