#include "Vt425_norm.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#define CHECK(e) do { if (!(e)) { std::fprintf(stderr,"%d: %s\n",__LINE__,#e); std::exit(2); } } while(0)
#ifndef NORM_SERIAL
#define NORM_SERIAL 1
#endif
struct Sim {
 Vt425_norm d;
 void tick(){ d.clk_i=0;d.eval();d.clk_i=1;d.eval();d.clk_i=0;d.eval(); }
 void reset(){d.start_i=0;d.rst_i=1;tick();d.rst_i=0;d.eval();CHECK(!d.done_o);
#if NORM_SERIAL
 CHECK(d.result_o==0);CHECK(d.count_o==0);
#endif
 }
 Sim(){d.a_i=0;d.b_i=0;reset();}
 void start(uint64_t p){d.a_i=uint32_t(p);d.b_i=uint32_t(p>>32);d.start_i=1;d.eval();}
};
static unsigned leading(uint64_t p){unsigned n=0; if(!p)return 64;while(!(p&(uint64_t(1)<<63))){p<<=1;++n;}return n;}
static void operation(uint64_t p){
 Sim s; unsigned n=leading(p);uint64_t expected=n==64?0:p<<n;
 s.start(p);
#if NORM_SERIAL
 CHECK(!s.d.done_o);s.tick();s.d.start_i=0;s.d.eval();
 unsigned skip=p && !(p>>32)?32:0;
 CHECK(s.d.count_o==(p?skip:64));CHECK(s.d.result_o==(p?p<<skip:0));
 unsigned shifts=p?n-skip:0;
 CHECK(bool(s.d.done_o)==(shifts==0));
 for(unsigned j=1;j<=shifts;++j){s.tick();CHECK(s.d.count_o==skip+j);CHECK(s.d.result_o==p<<(skip+j));CHECK(bool(s.d.done_o)==(j==shifts));}
 CHECK(s.d.done_o);CHECK(s.d.count_o==n);CHECK(s.d.result_o==expected);
 s.tick();CHECK(!s.d.done_o);s.tick();CHECK(!s.d.done_o);CHECK(s.d.result_o==expected);
#else
 CHECK(s.d.done_o);CHECK(s.d.count_o==n);CHECK(s.d.result_o==expected);
 s.tick();CHECK(s.d.done_o);s.d.start_i=0;s.d.eval();CHECK(!s.d.done_o);
#endif
}
int main(){
 operation(0);operation(UINT64_MAX);operation(0x123456789abcdef0ull);
 for(unsigned bit=0;bit<64;++bit){operation(uint64_t(1)<<bit);operation((uint64_t(1)<<bit)|((uint64_t(1)<<bit)-1));}
 uint64_t seed=0x1289abcdef435671ull;for(unsigned i=0;i<256;++i){seed^=seed<<13;seed^=seed>>7;seed^=seed<<17;operation(seed);}
#if NORM_SERIAL
 // Input mutation and start during work/completion cannot replace a request.
 Sim s;s.start(1);s.tick();s.d.start_i=1;s.d.a_i=0;s.d.b_i=0x80000000;
 for(unsigned j=1;j<=31;++j){s.tick();CHECK(s.d.count_o==32+j);CHECK(s.d.result_o==uint64_t(1)<<(32+j));CHECK(bool(s.d.done_o)==(j==31));}
 s.tick();CHECK(!s.d.done_o);CHECK(s.d.count_o==63);s.d.start_i=0;
 // Cancellation on every pending edge, including ready-before-commit.
 for(unsigned edge=0;edge<=31;++edge){Sim r;r.start(1);r.tick();r.d.start_i=0;for(unsigned j=0;j<edge;++j)r.tick();r.reset();for(unsigned j=0;j<35;++j){r.tick();CHECK(!r.d.done_o);}r.start(0x8000000000000000ull);r.tick();CHECK(r.d.done_o);CHECK(r.d.count_o==0);}
#endif
}
