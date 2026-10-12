#include "Vt425_mul.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <random>
#include <vector>
static Vt425_mul d;
static unsigned cases;
static void check(bool p,const char* s)  {
    if(!p) {
        std::fprintf(stderr,"case %u: %s\n",cases,s);
        std::exit(1);
    }
}
static void edge() {
    d.clk_i=0;
    d.eval();
    d.clk_i=1;
    d.eval();
    d.clk_i=0;
    d.eval();
}
static void reset() {
    d.start_i=0;
    d.rst_i=1;
    edge();
    d.rst_i=0;
    d.eval();
    check(!d.done_o,"reset done");
    check(d.product_o==0,"reset product");
}
static unsigned bits(uint32_t b) {
    unsigned n=0;
    do {
        ++n;
        b>>=1;
    }
    while(b);
    return n;
}
static void run(uint32_t a,uint32_t b,uint32_t c,bool sh) {
    ++cases;
    uint32_t mag= sh && (b>>31) ? uint32_t(0-b):b;
    uint64_t expected=uint64_t(a)*mag+c;
    if(sh&&(b>>31)) expected=uint64_t(0)-expected;
    unsigned iterations = MUL_ALGORITHM == 2 ? 3 : MUL_ALGORITHM == 1 ? (sh ? bits(mag) / 2 + 1 : 17) :
                                                (sh ? bits(mag) : 32);
    uint64_t old=d.product_o;
    d.a_i=a;
    d.b_i=b;
    d.add_i=c;
    d.short_i=sh;
    d.start_i=1;
    edge();
    // Poison inputs and keep start high throughout busy to prove no restart.
    d.a_i=0xdeadbeef;
    d.b_i=0xcafebabe;
    d.add_i=0xffffffff;
    d.short_i=!sh;
    d.eval();
    for(unsigned i=1;i<=iterations;++i) {
        check(bool(d.done_o)==(i==iterations),"completion edge count");
        if(i==iterations) check(d.product_o==expected,"pre-edge final product");
        else check(d.product_o==old,"result changed before completion");
        edge();
    }
    d.start_i=0;
    d.eval();
    check(!d.done_o,"completion must retire");
    check(d.product_o==expected,"latched product");
    for(unsigned i=0;i<3;++i) {
        edge();
        check(!d.done_o,"spurious completion");
        check(d.product_o==expected,"idle stability");
    }
}
int main(int argc,char**argv) {
    Verilated::commandArgs(argc,argv);
    reset();
    const uint32_t v[]= {
        0,1,2,3,4,0x7fffffff,0x80000000,0xffffffff,0xfffffffe,0xfffffffd,0x89abcdef,0x12345678
    }
    ;
    for(auto a:v)for(auto b:v)for(auto c:v)run(a,b,c,false);
    for(auto a:v)for(auto b:v)for(auto c:v)run(a,b,c,true);
    // Every top-bit position and its neighbours exercise radix-4 top carry,
    // particularly even-length magnitudes, with a nonzero carry-producing add.
    for (unsigned bit = 0; bit < 32; ++bit) {
        uint32_t power = uint32_t(1) << bit;
        for (uint32_t b : {power - 1, power, power + 1}) {
            run(0xffffffff, b, 0xffffffff, false);
            run(0xffffffff, b, 0xffffffff, true);
            run(0xffffffff, uint32_t(0) - b, 0xffffffff, true);
        }
    }
    // Limb boundaries discriminate unsigned 16-bit partial products and
    // carries from cross-product combination through the final add.
    for (uint32_t a : {0xffffu, 0x10000u, 0x1ffffu, 0xffff0001u, 0xffffffffu}) {
        for (uint32_t b : {0xffffu, 0x10000u, 0x1ffffu, 0xffff0001u, 0xffffffffu}) {
            for (uint32_t c : {0u, 1u, 0xffffffffu}) {
                run(a, b, c, false);
                run(a, b, c, true);
            }
        }
    }
    std::mt19937 rng(0x425531);
    for(unsigned i=0;i<10000;++i) {
        uint32_t a=rng(),b=rng(),c=rng();
        run(a,b,c,false);
        run(a,b,c,true);
    }
    // Cancel each DSP phase, including the combinational done phase before
    // its completion edge. Stock and radix-4 retain a mid-operation reset.
    for (bool sh : {false, true}) {
        for (unsigned cancel_after : (MUL_ALGORITHM == 2 ?
                std::vector<unsigned>{0, 1, 2} : std::vector<unsigned>{7})) {
            d.a_i=0xffffffff;
            d.b_i=0x80000000;
            d.add_i=123;
            d.short_i=sh;
            d.start_i=1;
            edge();
            d.start_i=0;
            for(unsigned i=0;i<cancel_after;++i)edge();
            reset();
            for(int i=0;i<40;++i) {
                edge();
                check(!d.done_o,"cancelled operation completed");
                check(d.product_o==0,"cancelled result escaped reset");
            }
            run(0x12345678,3,0,sh);
        }
    }
    std::printf("PASS algorithm %d: %u multiply operations, exact native edges, busy isolation and reset\n",
                MUL_ALGORITHM, cases);
}
