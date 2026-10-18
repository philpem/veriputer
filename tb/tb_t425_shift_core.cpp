// Independent core timing scoreboard: sample accepted decode before the edge
// and the architectural commit after it. Prefixes and fetch waits are excluded.
#include "Vt425_top.h"
#include "Vt425_top___024root.h"
#include "Vt425_top_t425_top.h"
#include "verilated.h"
#include "parallel_boot.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
#define CHECK(c) do { if (!(c)) { std::fprintf(stderr,"line %d: %s\n",__LINE__,#c); std::exit(2); } } while (0)
struct Sim {
    Vt425_top d;
    ParallelBoot boot;
    uint64_t cycle = 0, ticks = 0;

    void edge() {
        d.clk_i = 1; d.eval();
        d.clk_i = 0; d.eval();
        if (!d.rst_i) boot.observe(d);
    }

    void reload() {
        d.rst_i = 1;
        boot.reset_inputs(d);
        d.eval();
        edge();
        CHECK(!d.trace_valid_o && !d.wr_valid_o && !d.e_we_o);
        CHECK(!d.rootp->t425_top->core__DOT__shift_done);
        cycle = ticks = 0;
        d.rst_i = 0;
        d.eval();
        boot.run(d, [&]() {
            d.tick_i = cycle % 20 == 0;
            d.eval();
            if (d.tick_i) ++ticks;
            edge();
            CHECK(d.rootp->t425_top->core__DOT__clk0_r == ticks);
            ++cycle;
        });
    }

    void load(const char *path) {
        boot.load(path);
        reload();
    }
    bool run(uint32_t count,uint32_t value,bool right,unsigned alignment,
             bool error,bool interrupt=false) {
        bool accepted=false, committed=false, checked_error=false;
        uint64_t begin=0; unsigned commits=0;
        const uint32_t answer=count>=32 ? 0 : right ? value>>count : value<<count;
        for (unsigned guard=0;guard<5000;guard++,cycle++) {
            d.tick_i=(cycle%20)==0; d.eval();
            auto *r=d.rootp->t425_top;
            if (r->core__DOT__shift_start) {
                CHECK(!accepted); accepted=true; begin=cycle;
                CHECK(r->core__DOT__areg==count);
                CHECK(r->core__DOT__breg==value);
                CHECK(r->core__DOT__creg==0x13579bdf);
                CHECK(((r->core__DOT__status_reg>>31)&1)==error);
                // pc_now identifies the final opcode, not its first prefix.
                CHECK((r->core__DOT__pc_now&3)==alignment);
            }
            if (d.tick_i) ticks++;
            edge();
            CHECK(r->core__DOT__clk0_r==ticks);
            if (d.trace_valid_o && d.trace_fn_o==15 &&
                (d.trace_op_o==0x41 || d.trace_op_o==0x40)) {
                CHECK(accepted && !committed); committed=true; commits++;
                CHECK(cycle-begin+1==uint64_t(count)+2);
                CHECK(d.trace_op_o==(right ? 0x40u : 0x41u));
                CHECK(d.trace_a_o==answer && d.trace_b_o==0x13579bdf &&
                      d.trace_c_o==0x13579bdf);
                CHECK(((r->core__DOT__status_reg>>31)&1)==error);
            }
            if (accepted && !committed) {
                CHECK(r->core__DOT__areg==count);
                CHECK(r->core__DOT__breg==value);
                CHECK(r->core__DOT__creg==0x13579bdf);
                // This is the only architectural instruction pending here.
                CHECK(!d.trace_valid_o);
                if (interrupt && cycle-begin==13) {
                    std::printf("RESET_PENDING count=%u elapsed=14\n",count);
                    return false;
                }
            }
            if (committed && d.trace_valid_o && d.trace_fn_o==15 && d.trace_op_o==0x29) {
                CHECK(d.trace_a_o==(error ? 0u : 1u)); checked_error=true;
            }
            CHECK(!d.error_o);
            if (d.halted_o) {
                CHECK(commits==1 && checked_error);
                std::printf("PASS count=%u latency=%llu ticks=%llu\n",count,
                    static_cast<unsigned long long>(uint64_t(count)+2),
                    static_cast<unsigned long long>(ticks));
                return true;
            }
        }
        CHECK(false); return false;
    }
};
int main(int argc,char **argv) {
    Verilated::commandArgs(argc,argv); CHECK(argc==7 || argc==8);
    const uint32_t count=std::strtoull(argv[2],nullptr,0);
    const uint32_t value=std::strtoull(argv[3],nullptr,0);
    const bool right=std::atoi(argv[4]), error=std::atoi(argv[6]);
    const unsigned alignment=std::atoi(argv[5]);
    Sim s; s.load(argv[1]);
    if (argc==8) {
        CHECK(!s.run(count,value,right,alignment,error,true));
        s.load(argv[7]);
        CHECK(s.run(1,0x2468ace1,false,0,false));
    } else CHECK(s.run(count,value,right,alignment,error));
}
