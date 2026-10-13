// CRC core scoreboard uses accepted final decode and committed public trace.
// Reference arithmetic is polynomial feedback over a concatenated 64-bit word.
#include "Vt425_top.h"
#include "Vt425_top___024root.h"
#include "Vt425_top_t425_top.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
#ifndef CRC_TEST_ALGORITHM
#define CRC_TEST_ALGORITHM 0
#endif
#define CHECK(c) do { if (!(c)) { std::fprintf(stderr,"line %d: %s\n",__LINE__,#c); std::exit(2); } } while (0)
static uint32_t answer(uint32_t seed,uint32_t data,uint32_t generator,bool byte) {
    uint64_t polynomial=(uint64_t(seed)<<32)|data;
    for(unsigned bit=0;bit<(byte ? 8u : 32u);++bit) {
        const bool feedback=polynomial>>63;
        polynomial<<=1;
        if(feedback) polynomial^=uint64_t(generator)<<32;
    }
    return polynomial>>32;
}
struct Sim {
    Vt425_top d;
    Sim() { d.memory_init_hold_i = 0; }
    uint64_t cycle=0,ticks=0;
    void edge() { d.clk_i=1; d.eval(); d.clk_i=0; d.eval(); }
    void load(const char *path) {
        d.rst_i=1; d.tick_i=0; d.load_en_i=0; d.boot_en_i=0;
        d.boot_iptr_i=0x80000070; d.eval(); edge();
        FILE *f=std::fopen(path,"rb"); CHECK(f);
        std::vector<uint8_t> bytes; int byte;
        while((byte=std::fgetc(f))!=EOF) bytes.push_back(byte);
        CHECK(!std::ferror(f)); std::fclose(f);
        bytes.resize((bytes.size()+3)&~size_t(3),0);
        for(unsigned i=0;i<bytes.size();i+=4) {
            d.load_en_i=1; d.load_widx_i=(0x80000070+i)/4;
            d.load_data_i=uint32_t(bytes[i])|(uint32_t(bytes[i+1])<<8)|
                (uint32_t(bytes[i+2])<<16)|(uint32_t(bytes[i+3])<<24);
            edge();
        }
        d.load_en_i=0; d.rst_i=0; cycle=ticks=0; d.eval();
#if CRC_TEST_ALGORITHM == 0
        CHECK(!d.rootp->t425_top->core__DOT__crc_done);
#endif
    }
    bool run(uint32_t seed,uint32_t data,uint32_t generator,bool byte,
             unsigned alignment,bool error,bool interrupt=false) {
        bool accepted=false,committed=false,checked_error=false;
        uint64_t begin=0; unsigned commits=0;
        const uint32_t crc=answer(seed,data,generator,byte);
        const uint64_t latency=CRC_TEST_ALGORITHM==0 ? (byte ? 11 : 35) : 1;
        for(unsigned guard=0;guard<5000;++guard,++cycle) {
            d.tick_i=(cycle%20)==0; d.eval();
            auto *r=d.rootp->t425_top;
            // Match the actual accepted decode gate, not a preceding prefix
            // or a fetched opcode waiting for the data-port/scheduler gate.
            const bool decode=r->core__DOT__body_en && r->core__DOT__state==1 &&
                r->core__DOT__dfn==15 && !r->core__DOT__decode_unit_blocked &&
                (r->core__DOT__op_now==0x74 || r->core__DOT__op_now==0x75);
            if(decode) {
                CHECK(!accepted); accepted=true; begin=cycle;
                CHECK(r->core__DOT__areg==data && r->core__DOT__breg==seed &&
                      r->core__DOT__creg==generator);
                CHECK(((r->core__DOT__status_reg>>31)&1)==error);
                CHECK((r->core__DOT__pc_now&3)==alignment);
#if CRC_TEST_ALGORITHM == 0
                CHECK(r->core__DOT__crc_start);
#endif
            }
            if(d.tick_i) ++ticks;
            edge(); CHECK(r->core__DOT__clk0_r==ticks);
            if(d.trace_valid_o && d.trace_fn_o==15 &&
               (d.trace_op_o==0x74 || d.trace_op_o==0x75)) {
                CHECK(accepted && !committed); committed=true; ++commits;
                CHECK(cycle-begin+1==latency);
                CHECK(d.trace_op_o==(byte ? 0x75u : 0x74u));
                CHECK(d.trace_a_o==crc && d.trace_b_o==generator && d.trace_c_o==crc);
                CHECK(r->core__DOT__areg==crc && r->core__DOT__breg==generator &&
                      r->core__DOT__creg==crc);
                CHECK(((r->core__DOT__status_reg>>31)&1)==error);
                CHECK(!d.wr_valid_o && !d.e_we_o);
            }
            if(accepted && !committed) {
                CHECK(r->core__DOT__areg==data && r->core__DOT__breg==seed &&
                      r->core__DOT__creg==generator);
                CHECK(((r->core__DOT__status_reg>>31)&1)==error);
                CHECK(!d.trace_valid_o && !d.wr_valid_o && !d.e_we_o);
                if(interrupt && cycle-begin==4) return false;
            }
            if(committed && d.trace_valid_o && d.trace_fn_o==15 && d.trace_op_o==0x29) {
                CHECK(d.trace_a_o==(error ? 0u : 1u)); checked_error=true;
            }
            CHECK(!d.error_o);
            if(d.halted_o) {
                CHECK(commits==1 && checked_error);
                std::printf("PASS byte=%u algorithm=%u latency=%llu ticks=%llu\n",
                    unsigned(byte),unsigned(CRC_TEST_ALGORITHM),
                    static_cast<unsigned long long>(latency),
                    static_cast<unsigned long long>(ticks));
                return true;
            }
        }
        CHECK(false); return false;
    }
};
int main(int argc,char **argv) {
    Verilated::commandArgs(argc,argv); CHECK(argc==8 || argc==9);
    const uint32_t seed=std::strtoull(argv[2],nullptr,0);
    const uint32_t data=std::strtoull(argv[3],nullptr,0);
    const uint32_t generator=std::strtoull(argv[4],nullptr,0);
    const bool byte=std::atoi(argv[5]),error=std::atoi(argv[7]);
    const unsigned alignment=std::atoi(argv[6]);
    Sim s; s.load(argv[1]);
    if(argc==9) {
        CHECK(CRC_TEST_ALGORITHM==0);
        CHECK(!s.run(seed,data,generator,byte,alignment,error,true));
        s.load(argv[8]);
        CHECK(s.run(0,0x81000000,0,true,2,false));
    } else CHECK(s.run(seed,data,generator,byte,alignment,error));
}
