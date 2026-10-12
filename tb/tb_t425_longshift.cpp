// Independent public-interface double-word arithmetic and accepted-edge checks.
#include "Vt425_longshift.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>

#define CHECK(c) do { if (!(c)) { std::fprintf(stderr, "line %d: %s\n", __LINE__, #c); std::exit(2); } } while (0)
#ifndef SHIFT_SERIAL
#define SHIFT_SERIAL 0
#endif
struct Sim {
    Vt425_longshift d;
    void tick() { d.clk_i=0; d.eval(); d.clk_i=1; d.eval(); d.clk_i=0; d.eval(); }
    void reset() { d.rst_i=1; tick(); CHECK(!d.done_o); CHECK(d.result_o==0); d.rst_i=0; d.start_i=0; d.eval(); CHECK(!d.done_o); }
    Sim() { d.start_i=0; reset(); }
    void start(uint64_t value, uint32_t count, bool right) {
        d.value_i=value; d.count_i=count; d.right_i=right; d.start_i=1;
        tick();
#if SHIFT_SERIAL
        d.start_i=0; d.eval();
#endif
    }
};
static uint64_t answer(uint64_t value, unsigned count, bool right) {
    return count >= 64 ? 0 : right ? value >> count : value << count;
}
static unsigned shifts(unsigned count) { return count < 32 ? count : count - 32; }
static void finish(Sim &s, uint64_t value, unsigned count, bool right, bool poison) {
#if SHIFT_SERIAL
    CHECK(bool(s.d.done_o) == (shifts(count) == 0));
    if (poison) {
        s.d.start_i=1; s.d.value_i=~value; s.d.count_i=1; s.d.right_i=!right;
    }
    for (unsigned edge=1; edge<=shifts(count); ++edge) {
        s.tick(); CHECK(bool(s.d.done_o) == (edge == shifts(count)));
    }
#else
    (void)poison;
    CHECK(s.d.done_o);
    s.d.start_i=0; s.d.eval();
#endif
    CHECK(s.d.result_o == answer(value,count,right));
#if SHIFT_SERIAL
    // Requests on the completion edge must not replace the accepted result.
    s.d.start_i=1; s.d.value_i=~value; s.d.count_i=1; s.d.right_i=!right;
#endif
    s.tick(); CHECK(!s.d.done_o); CHECK(s.d.result_o==answer(value,count,right));
    s.d.start_i=0; s.tick(); CHECK(!s.d.done_o);
}
int main() {
    for (bool right : {false,true}) {
        for (uint64_t value : {uint64_t(0),uint64_t(1),uint64_t(1)<<31,
                uint64_t(1)<<32,uint64_t(1)<<63,UINT64_MAX,uint64_t(0x89abcdef12345679)}) {
            for (unsigned count=0; count<=64; ++count) {
                Sim s; s.start(value,count,right); finish(s,value,count,right,true);
                s.start(0x8000000000000001,1,!right);
                finish(s,0x8000000000000001,1,!right,false);
            }
        }
        for (uint32_t count : {65u,0x80000000u,UINT32_MAX}) {
            Sim invalid; invalid.start(UINT64_MAX,count,right);
            CHECK(invalid.d.done_o); CHECK(invalid.d.result_o==0);
            invalid.d.start_i=0; invalid.d.eval();
            invalid.tick(); CHECK(!invalid.d.done_o); CHECK(invalid.d.result_o==0);
        }
#if SHIFT_SERIAL
        // Reset immediately after capture (including the word-skip capture),
        // during shifting, and after done before the core completion edge.
        for (unsigned count : {0u,1u,31u,32u,33u,63u,64u}) {
            for (unsigned elapsed : {0u,1u,shifts(count)}) {
                if (elapsed > shifts(count)) continue;
                Sim s; s.start(0x89abcdef12345679,count,right);
                for (unsigned edge=0;edge<elapsed;++edge) s.tick();
                s.d.start_i=1; s.d.value_i=UINT64_MAX; s.d.count_i=32;
                s.d.right_i=!right;
                s.reset(); // Reset wins over a simultaneous request/word skip.
                for (unsigned edge=0;edge<40;++edge) { s.tick(); CHECK(!s.d.done_o); }
                s.start(0x8000000000000001,1,!right);
                finish(s,0x8000000000000001,1,!right,true);
            }
        }
#else
        Sim s; s.start(0x89abcdef12345679,64,right); CHECK(s.d.done_o);
        s.reset(); s.start(0x123456789abcdef0,0,right);
        CHECK(s.d.done_o); CHECK(s.d.result_o==0x123456789abcdef0);
#endif
    }
}
