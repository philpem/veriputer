// Independent core timing scoreboard: sample accepted decode before the edge
// and the architectural commit after it. Prefixes and fetch waits are excluded.
#include "Vt425_top.h"
#include "Vt425_top___024root.h"
#include "Vt425_top_t425_top.h"
#include "verilated.h"
#include "batch_args.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>
#ifndef MUL_CORE_STEPS
#define MUL_CORE_STEPS 32
#endif
// Include the complete input record when a case in a batch fails.
static std::string case_context;
#define CHECK(c) do { if (!(c)) { std::fprintf(stderr,"%s\nline %d: %s\n",case_context.c_str(),__LINE__,#c); std::exit(2); } } while (0)
struct Sim  {
    Vt425_top d;
    Sim() { d.memory_init_hold_i = 0; }
    uint64_t cycle=0, ticks=0;
    void edge()  {
        d.clk_i=1;
        d.eval();
        d.clk_i=0;
        d.eval();
    }
    void load(const char *path)  {
        d.rst_i=1;
        d.tick_i=0;
        d.load_en_i=0;
        d.boot_en_i=0;
        d.boot_iptr_i=0x80000070;
        d.eval();
        edge();
        FILE *f=std::fopen(path,"rb");
        CHECK(f);
        std::vector<uint8_t> bytes;
        int byte;
        while ((byte=std::fgetc(f))!=EOF) bytes.push_back(byte);
        std::fclose(f);
        bytes.resize((bytes.size()+3)&~size_t(3),0);
        for (unsigned i=0;i<bytes.size();i+=4)  {
            d.load_en_i=1;
            d.load_widx_i=(0x80000070+i)/4;
            d.load_data_i=uint32_t(bytes[i]) | (uint32_t(bytes[i+1])<<8) |                 (uint32_t(bytes[i+2])<<16) | (uint32_t(bytes[i+3])<<24);
            edge();
        }
        d.load_en_i=0;
        d.rst_i=0;
        cycle=ticks=0;
        d.eval();
        CHECK(!d.rootp->t425_top->core__DOT__mul_done);
    }
    bool run(uint32_t op,uint32_t a,uint32_t b,uint32_t c,uint32_t ea,uint32_t eb,uint32_t ec,unsigned latency,unsigned alignment,bool before,bool after,int interrupt_after=-1,bool halt_expected=false)  {
        bool accepted=false,committed=false,checked=false;
        uint64_t begin=0;
        unsigned commits=0;
        for(unsigned guard=0;guard<3000;guard++,cycle++)  {
            d.tick_i=(cycle%20)==0;
            d.eval();
            auto*r=d.rootp->t425_top;
            if(r->core__DOT__mul_start) {
                CHECK(!accepted);
                accepted=true;
                begin=cycle;
                CHECK(r->core__DOT__areg==a&&r->core__DOT__breg==b&&r->core__DOT__creg==c);
                CHECK((r->core__DOT__pc_now&3)==alignment);
                CHECK(((r->core__DOT__status_reg>>31)&1)==before);
            }
            if(d.tick_i)ticks++;
            edge();
            CHECK(r->core__DOT__clk0_r==ticks);
            if(d.trace_valid_o&&d.trace_fn_o==15&&d.trace_op_o==op) {
                CHECK(accepted&&!committed);
                committed=true;
                commits++;
                CHECK(cycle-begin+1==latency);
                CHECK(d.trace_a_o==ea&&d.trace_b_o==eb&&d.trace_c_o==ec);
                CHECK(((r->core__DOT__status_reg>>31)&1)==after);
            }
            if(accepted&&!committed) {
                CHECK(r->core__DOT__areg==a&&r->core__DOT__breg==b&&r->core__DOT__creg==c);
                CHECK(!d.trace_valid_o);
                if(interrupt_after>=0&&cycle-begin==unsigned(interrupt_after))return false;
            }
            if(committed&&d.trace_valid_o&&d.trace_fn_o==15&&d.trace_op_o==0x29) {
                CHECK(d.trace_a_o==(after?0u:1u));
                checked=true;
            }
            if(halt_expected && d.halted_o) {
                CHECK(committed&&commits==1&&!checked);
                return true;
            }
            CHECK(!d.error_o);
            if(d.halted_o) {
                CHECK(commits==1&&checked);
                return true;
            }
        }
        CHECK(false);
        return false;
    }
}
;
static int run_case(int argc,char**argv) {
    CHECK(argc==14||argc==16);
    uint32_t v[12];
    for(int i=0;i<12;i++)v[i]=std::strtoull(argv[i+2],nullptr,0);
    Sim s;
    s.load(argv[1]);
    if(argc==16) {
        CHECK(!s.run(v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8],v[9],v[10],std::strtoul(argv[15],nullptr,0)));
        s.load(argv[14]);
        CHECK(s.run(0x31,1,2,3,5,0,0,MUL_CORE_STEPS+1,0,false,false));
    }
    else CHECK(s.run(v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8],v[9],v[10],-1,v[11]));
    return 0;
}

// One quoted argument vector per logical record (quoted newlines allowed).
// Each run_case owns a fresh DUT and performs the same reset/load sequence
// as the original standalone invocation.
int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    if (argc != 2 || std::string(argv[1]) != "--batch")
        return run_case(argc, argv);
    std::string line;
    unsigned count = 0;
    while (read_batch_record(std::cin, line)) {
        case_context = "batch case " + std::to_string(count + 1) + ": " + line;
        std::istringstream input(line);
        std::vector<std::string> args{argv[0]};
        input >> std::ws;
        while (input.peek() != std::char_traits<char>::eof()) {
            std::string arg;
            CHECK(bool(input >> std::quoted(arg)));
            args.push_back(arg);
            input >> std::ws;
        }
        CHECK(args.size() > 1);
        std::vector<char *> pointers;
        for (auto &arg : args) pointers.push_back(&arg[0]);
        const int result = run_case(int(pointers.size()), pointers.data());
        if (result) return result;
        ++count;
    }
    CHECK(!std::cin.bad());
    CHECK(count > 0);
    std::printf("batch-ok %u\n", count);
    return 0;
}
