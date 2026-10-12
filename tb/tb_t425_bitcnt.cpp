#include "Vt425_bitcnt.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>
#define CHECK(e) do { if (!(e)) { std::fprintf(stderr,"%d: %s\n",__LINE__,#e); std::exit(2); } } while (0)
#ifndef BITCNT_ALGORITHM
#define BITCNT_ALGORITHM 0
#endif
struct Sim {
 Vt425_bitcnt d;
 void edge() {d.clk_i=1;d.eval();d.clk_i=0;d.eval();}
 void reset() {d.start_i=0;d.rst_i=1;d.eval();edge();d.rst_i=0;d.eval();CHECK(!d.done_o);}
 Sim() {d.value_i=0;d.add_i=0;reset();}
};
static unsigned bits(uint32_t a) {unsigned n=0;while(a){n+=a&1;a>>=1;}return n;}
static unsigned length(uint32_t a) {unsigned n=0;while(a){++n;a>>=1;}return n;}
static void run(uint32_t a,uint32_t b,bool disturb=false) {
 Sim s;s.d.value_i=a;s.d.add_i=b;s.d.start_i=1;s.d.eval();
 const unsigned target=BITCNT_ALGORITHM ? 1 : (a ? length(a)+1 : 1);
 for(unsigned edge=1;edge<=target;++edge) {
   CHECK(bool(s.d.done_o)==(edge==target));
   if(edge==target) CHECK(s.d.result_o==uint32_t(b+bits(a)));
   s.edge();
   if(edge==1) {
     s.d.start_i=0;
     if(disturb && target>1) {s.d.start_i=1;s.d.value_i=0xffffffff;s.d.add_i=17;}
     s.d.eval();
   }
 }
 s.d.start_i=0;s.d.eval();CHECK(!s.d.done_o);
 s.edge();CHECK(!s.d.done_o);
 if(!BITCNT_ALGORITHM) CHECK(s.d.result_o==uint32_t(b+bits(a)));
}
int main() {
 // Zero bypass must not defeat reset when the request remains asserted.
 if(!BITCNT_ALGORITHM) {
   Sim s;s.d.rst_i=1;s.d.start_i=1;s.d.value_i=0;s.d.add_i=0x12345678;s.d.eval();
   CHECK(!s.d.done_o);s.edge();CHECK(!s.d.done_o);CHECK(s.d.result_o==0);
   s.edge();CHECK(!s.d.done_o);CHECK(s.d.result_o==0);
   // The same held request becomes valid when reset is released.
   s.d.rst_i=0;s.d.eval();CHECK(s.d.done_o);CHECK(s.d.result_o==0x12345678);
   s.edge();s.d.start_i=0;s.d.eval();CHECK(!s.d.done_o);CHECK(s.d.result_o==0x12345678);
 }

 for(uint32_t a:{0u,1u,2u,3u,0x55555555u,0xaaaaaaaau,0x80000000u,0x80000001u,0xffffffffu})
   for(uint32_t b:{0u,23u,0xfffffff0u,0xffffffffu}) run(a,b,true);
 for(unsigned k=0;k<32;++k) {run(uint32_t(1)<<k,0xffffffff,true);run((uint32_t(1)<<k)-1,17);}
 uint32_t random=0x82381234;
 for(unsigned k=0;k<300;++k) {random^=random<<13;random^=random>>17;random^=random<<5;run(random,~random,true);}
 if(!BITCNT_ALGORITHM) {
   // Cancel in setup, every intermediate shift, and just before retirement.
   for(unsigned cancel=0;cancel<=32;++cancel) {
     Sim s;s.d.value_i=0x80000001;s.d.add_i=0xffffffff;s.d.start_i=1;s.d.eval();
     for(unsigned j=0;j<cancel;++j) {s.edge();s.d.start_i=0;s.d.eval();}
     s.reset();CHECK(s.d.result_o==0);
     s.d.value_i=1;s.d.add_i=7;s.d.start_i=1;s.d.eval();s.edge();
     s.d.start_i=0;s.d.eval();CHECK(s.d.done_o);CHECK(s.d.result_o==8);
     s.edge();CHECK(!s.d.done_o);
   }
 }
}
