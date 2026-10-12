#include "Vt425_div.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <random>
#ifndef DIV_ALGORITHM_TEST
#define DIV_ALGORITHM_TEST 0
#endif
static Vt425_div d;
static unsigned cases;
static constexpr unsigned steps = DIV_ALGORITHM_TEST == 2 ? 8 : (DIV_ALGORITHM_TEST == 1 ? 16 : 32);
static void check(bool p,const char* s) {
    if(!p) { std::fprintf(stderr,"case %u: %s\n",cases,s); std::exit(1); }
}
static void edge() {
    d.clk_i=0; d.eval(); d.clk_i=1; d.eval(); d.clk_i=0; d.eval();
}
static void reset() {
    d.start_i=0; d.rst_i=1; edge(); d.rst_i=0; d.eval();
    check(!d.done_o && !d.quot_o && !d.rem_o,"reset outputs");
}
// Fixed-width reference of the ORIGINAL recurrence, including discarded
// zero-divisor/overflow outputs; valid inputs also get an independent /,% check.
static void reference(uint64_t n,uint32_t v,uint64_t &q,uint32_t &r) {
    constexpr uint64_t mask=(uint64_t(1)<<34)-1;
    uint64_t acc=n>>32; q=0;
    for(int bit=31;bit>=0;--bit) {
        bool negative=acc&(uint64_t(1)<<33);
        acc=((acc<<1)|((n>>bit)&1))&mask;
        acc=(negative?acc+v:acc-v)&mask;
        q=(q<<1)|(!(acc&(uint64_t(1)<<33)));
    }
    r=uint32_t(acc)+((acc&(uint64_t(1)<<33))?v:0);
    if(v && (n>>32)<v) check(q==n/v && r==n%v,"reference agreement");
}
static void launch(uint64_t n,uint32_t v) {
    d.dividend_i=n; d.divisor_i=v; d.start_i=1; edge(); d.start_i=0;
}
static void finish(uint64_t n,uint32_t v,uint64_t oldq,uint32_t oldr) {
    uint64_t q; uint32_t r; reference(n,v,q,r);
    d.dividend_i=0xdeadbeefcafebabeULL; d.divisor_i=0;
    for(unsigned i=1;i<=steps;++i) {
        edge(); check(bool(d.done_o)==(i==steps),"completion edge count");
        check(d.quot_o==(i==steps?q:oldq),"full quotient/early output");
        check(d.rem_o==(i==steps?r:oldr),"remainder/early output");
    }
    for(int i=0;i<3;++i) { edge(); check(!d.done_o,"done pulse");
        check(d.quot_o==q && d.rem_o==r,"idle outputs"); }
}
static void run(uint64_t n,uint32_t v) {
    ++cases; uint64_t oldq=d.quot_o; uint32_t oldr=d.rem_o;
    launch(n,v); check(!d.done_o,"launch done"); finish(n,v,oldq,oldr);
}
int main(int argc,char**argv) {
    Verilated::commandArgs(argc,argv); reset();
    const uint32_t vals[]={0,1,2,3,0x7fffffff,0x80000000,0xfffffffe,0xffffffff};
    for(auto h:vals)for(auto l:vals)for(auto v:vals)run((uint64_t(h)<<32)|l,v);
    std::mt19937 rng(0x425d1);
    for(int i=0;i<10000;++i) {
        uint32_t v=rng()|1,h=rng()%v,l=rng(); run((uint64_t(h)<<32)|l,v);
        run(uint64_t(rng()),v); // signed-operation magnitudes use high=0
    }
    // Unrestricted high words exercise the fixed-width raw recurrence even
    // when the architectural LDIV result would be discarded.
    for(int i=0;i<2000;++i) {
        uint32_t h=rng(),l=rng(),v=rng();
        run((uint64_t(h)<<32)|l,v);
        if(i%16==0)run((uint64_t(h)<<32)|l,0);
    }
    // Actual interface contract: a start while busy RESTARTS, even on the
    // edge that would otherwise have completed the previous operation.
    for(unsigned delay:{0u,3u,steps-1}) {
        uint64_t oldq=d.quot_o; uint32_t oldr=d.rem_o;
        launch(0xffffffff,3);
        for(unsigned i=0;i<delay;++i)edge();
        launch(0x123456789abcdefULL,0x12345678);
        finish(0x123456789abcdefULL,0x12345678,oldq,oldr);
    }
    // Reset cancels both a middle iteration and the would-be completion.
    // It also wins over a simultaneous start and acts only on a clock edge.
    for(unsigned delay:{4u,steps-1}) {
        launch(999,7); for(unsigned i=0;i<delay;++i)edge();
        uint64_t oldq=d.quot_o; uint32_t oldr=d.rem_o;
        d.rst_i=1; d.start_i=1; d.eval();
        check(d.quot_o==oldq && d.rem_o==oldr && !d.done_o,"synchronous reset");
        edge(); d.rst_i=0; d.start_i=0; d.eval();
        check(!d.done_o && !d.quot_o && !d.rem_o,"reset overrides start");
        for(unsigned i=0;i<steps+3;++i) { edge(); check(!d.done_o,"cancelled completion"); }
    }
    run(123,7);
    std::printf("PASS %u divides, %u iteration edges, restart and reset\n",cases,steps);
}
