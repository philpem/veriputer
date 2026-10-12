// Independent shifter value/edge checks. Counted timing is intentionally not
// inferred from the RTL's private counter; inspect only public result/done.
#include "Vt425_shift.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>

#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "%d: %s\n", __LINE__, #expr); std::exit(2); } } while (0)
#ifndef SHIFT_ACCURATE
#define SHIFT_ACCURATE 0
#endif
struct Sim {
    Vt425_shift d;
    void tick() { d.clk_i=0; d.eval(); d.clk_i=1; d.eval(); d.clk_i=0; d.eval(); }
    void reset() { d.rst_i=1; tick(); d.rst_i=0; d.start_i=0; d.eval(); CHECK(!d.done_o); CHECK(d.result_o==0); }
    Sim() { d.start_i=0; reset(); }
    void start(uint32_t value, uint32_t count, bool right) {
        d.value_i=value; d.count_i=count; d.right_i=right; d.start_i=1;
        tick(); d.start_i=0; d.eval();
    }
};
static uint32_t shifted(uint32_t value, uint32_t count, bool right) {
    return count >= 32 ? 0 : (right ? value >> count : value << count);
}
static void operation(uint32_t value, uint32_t count, bool right) {
    Sim s;
    s.start(value,count,right);
#if SHIFT_ACCURATE
    CHECK(s.d.result_o == value);
    CHECK(bool(s.d.done_o) == (count == 0));
    for (uint32_t edge=1; edge<=count; ++edge) {
        s.tick();
        CHECK(s.d.result_o == shifted(value,edge,right));
        CHECK(bool(s.d.done_o) == (edge == count));
    }
    CHECK(s.d.done_o); // The following edge is the core completion edge.
#else
    CHECK(s.d.done_o);
#endif
    CHECK(s.d.result_o == shifted(value,count,right));
    s.tick(); CHECK(!s.d.done_o);
    CHECK(s.d.result_o == shifted(value,count,right));
    s.tick(); CHECK(!s.d.done_o);
}
int main() {
    for (bool right : {false,true}) {
        for (uint32_t value : {0u,1u,0x80000001u,0xffffffffu,0x12345678u})
            for (uint32_t count : {0u,1u,7u,31u,32u,33u,63u,64u,1000u})
                operation(value,count,right);
#if SHIFT_ACCURATE
        Sim huge;
        huge.start(0x80000001,UINT32_MAX,right);
        for (unsigned edge=1;edge<=40;++edge) {
            huge.tick(); CHECK(!huge.d.done_o);
            CHECK(huge.d.result_o == shifted(0x80000001,edge,right));
        }
        huge.reset(); // An enormous unsigned count remains pending until reset.
        huge.start(0x89abcdef,0,right); CHECK(huge.d.done_o);
        huge.tick(); CHECK(!huge.d.done_o); CHECK(huge.d.result_o==0x89abcdef);
        Sim busy;
        busy.start(0x12345678,5,right);
        // Change every request input while busy. The original request wins.
        busy.d.start_i=1; busy.d.count_i=0; busy.d.value_i=0xffffffff;
        busy.d.right_i=!right;
        for (unsigned edge=1;edge<=5;++edge) {
            busy.tick(); CHECK(busy.d.result_o == shifted(0x12345678,edge,right));
            CHECK(bool(busy.d.done_o) == (edge==5));
        }
        busy.tick(); // Start asserted on completion must also be ignored.
        CHECK(!busy.d.done_o); CHECK(busy.d.result_o==shifted(0x12345678,5,right));
        busy.d.start_i=0; busy.tick(); CHECK(!busy.d.done_o);
        busy.start(0x55,1,right); busy.tick(); CHECK(busy.d.done_o);
        busy.tick(); CHECK(!busy.d.done_o);
#else
        operation(0x80000001,UINT32_MAX,right);
        Sim fast;
        fast.start(0x80,1,right); CHECK(fast.d.done_o);
        fast.start(0x10,2,right); CHECK(fast.d.done_o);
        CHECK(fast.d.result_o==shifted(0x10,2,right));
        fast.reset(); CHECK(!fast.d.done_o);
#endif
    }
}
