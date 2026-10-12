// Independent 64-bit polynomial recurrence and exact public-interface timing.
#include "Vt425_crc.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>
#ifndef CRC_ALGORITHM_TEST
#define CRC_ALGORITHM_TEST 0
#endif
#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "%d: %s\n", __LINE__, #expr); std::exit(2); } } while (0)
struct Sim {
    Vt425_crc d;
    void tick() { d.clk_i=0; d.eval(); d.clk_i=1; d.eval(); d.clk_i=0; d.eval(); }
    Sim() { d.rst_i=1; d.start_i=0; tick(); d.rst_i=0; d.eval(); CHECK(!d.done_o); }
    void drive(uint32_t state, uint32_t data, uint32_t generator, bool byte) {
        d.state_i=state; d.data_i=data; d.generator_i=generator; d.byte_i=byte; d.eval();
    }
};
static uint64_t step(uint64_t value, uint32_t generator) {
    const bool feedback = value >> 63;
    value <<= 1;
    if (feedback) value ^= uint64_t(generator) << 32;
    return value;
}
static void operation(uint32_t state, uint32_t data, uint32_t generator, bool byte) {
    Sim s; s.drive(state,data,generator,byte);
    const unsigned bits=byte ? 8 : 32;
    uint64_t reference=(uint64_t(state)<<32)|data;
#if CRC_ALGORITHM_TEST == 0
    s.d.start_i=1; s.tick(); s.d.start_i=0; s.d.eval();
    CHECK(!s.d.done_o && s.d.result_o==state);
    // Flip every live operand while busy: only the latched request may act.
    s.drive(~state,~data,~generator,!byte);
    for (unsigned bit=0;bit<bits;++bit) {
        reference=step(reference,generator); s.tick();
        CHECK(!s.d.done_o);
        CHECK(s.d.result_o==uint32_t(reference>>32));
    }
    s.tick(); CHECK(s.d.done_o); // Overhead edge, before completion edge.
    CHECK(s.d.result_o==uint32_t(reference>>32));
    s.tick(); CHECK(!s.d.done_o); // bits+3 edges from start through completion.
    CHECK(s.d.result_o==uint32_t(reference>>32));
#else
    for (unsigned bit=0;bit<bits;++bit) reference=step(reference,generator);
    s.d.start_i=1; s.d.eval(); // Must be ready before the decode edge.
    CHECK(s.d.done_o && s.d.result_o==uint32_t(reference>>32));
    s.tick(); CHECK(s.d.done_o && s.d.result_o==uint32_t(reference>>32));
    s.d.start_i=0; s.d.eval(); CHECK(!s.d.done_o);
#endif
}
static uint32_t random_word(uint32_t &state) {
    state ^= state<<13; state ^= state>>17; state ^= state<<5; return state;
}
int main() {
    for (bool byte : {false,true}) {
        for (uint32_t generator : {0u,1u,0x04c11db7u,0x80000000u,0xffffffffu})
            for (uint32_t seed : {0u,1u,0x80000000u,0xffffffffu})
                for (uint32_t data : {0u,1u,0x80000000u,0xff123456u,0xffffffffu})
                    operation(seed,data,generator,byte);
        uint32_t random=0xc0ffee;
        for (unsigned n=0;n<128;++n) {
            const uint32_t seed=random_word(random), data=random_word(random), generator=random_word(random);
            operation(seed,data,generator,byte);
        }
        // Explicit arbitrary-generator zero-seed vectors distinguish the MSB
        // byte from the LSB byte: no feedback yet, so result equals top byte.
        Sim literal; literal.drive(0,0x81123456,0x04c11db7,true);
#if CRC_ALGORITHM_TEST == 0
        literal.d.start_i=1; literal.tick(); literal.d.start_i=0;
        for(unsigned n=0;n<9;++n) literal.tick();
        CHECK(literal.d.done_o && literal.d.result_o==0x81);
#else
        literal.d.start_i=1; literal.d.eval();
        CHECK(literal.d.done_o && literal.d.result_o==0x81);
#endif
#if CRC_ALGORITHM_TEST == 0
        Sim busy; busy.drive(0xffffffff,0x12345678,0x04c11db7,byte);
        busy.d.start_i=1; busy.tick();
        uint64_t value=0xffffffff12345678ULL;
        busy.drive(0,0,0,!byte); // Held start must not restart a running request.
        for(unsigned n=0;n<(byte?8u:32u);++n) {
            value=step(value,0x04c11db7); busy.tick(); CHECK(!busy.d.done_o);
        }
        busy.tick(); CHECK(busy.d.done_o && busy.d.result_o==uint32_t(value>>32));
        busy.tick(); CHECK(!busy.d.done_o); // Ignore start on this edge too.
        busy.d.start_i=0; busy.tick(); CHECK(!busy.d.done_o);
        Sim aborted; aborted.drive(0xffffffff,0xffffffff,0xffffffff,byte);
        aborted.d.start_i=1; aborted.tick(); aborted.d.start_i=0;
        for(unsigned n=0;n<3;++n) aborted.tick();
        aborted.d.rst_i=1; aborted.tick();
        CHECK(!aborted.d.done_o && aborted.d.result_o==0);
        aborted.d.rst_i=0; aborted.tick(); CHECK(!aborted.d.done_o);
        aborted.drive(0,0x81000000,0,true); aborted.d.start_i=1; aborted.tick();
        aborted.d.start_i=0;
        for(unsigned n=0;n<9;++n) aborted.tick();
        CHECK(aborted.d.done_o && aborted.d.result_o==0x81);
#else
        literal.d.rst_i=1; literal.d.eval(); CHECK(!literal.d.done_o);
#endif
    }
}
