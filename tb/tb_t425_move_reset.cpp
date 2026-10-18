// MOVE word-state reset cancellation after genuine parallel-link boot.
#include "Vt425_top.h"
#include "Vt425_top___024root.h"
#include "Vt425_top_t425_top.h"
#include "verilated.h"
#include "parallel_boot.h"
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <vector>
#include <fstream>
#include <iterator>
int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    if (argc < 3) return 2;
    int trigger = atoi(argv[2]); // raise after this many committed instructions
    int drop = argc > 3 ? atoi(argv[3]) : -1;
    int rise = argc > 4 ? atoi(argv[4]) : -1;
    int copy_trigger = argc > 5 ? atoi(argv[5]) : -1;
    bool link = argc > 6 && atoi(argv[6]);
    int cycle_drop = argc > 7 ? atoi(argv[7]) : -1;
    int cycle_rise = argc > 8 ? atoi(argv[8]) : -1;
    Vt425_top m;
    ParallelBoot boot;
    boot.load(argv[1]);
    auto cycle=[&](){
        m.clk_i=0;
        // This reset-cancellation fixture offers no external timer pulses.
        m.tick_i = 0;
        m.eval();m.clk_i=1;m.eval();m.clk_i=0;m.eval();
        if(!m.rst_i)boot.observe(m);
    };
    m.clk_i=0;m.rst_i=1;boot.reset_inputs(m);cycle();
    m.rst_i=0;m.eval();boot.run(m,cycle);
    int wanted=atoi(argv[2]);
    bool found=false;
    for(int c=0;c<30000;c++) {
        m.clk_i=0; m.eval();
        auto *r=m.rootp->t425_top;
        if(r->core__DOT__state==wanted && (r->core__DOT__mv_len!=0 || wanted==116)) {
            found=true;
            m.rst_i=1; m.eval();
            if(r->core__DOT__mv_word_write || r->core__DOT__mv_word_read) return 10;
            cycle();
            if(m.wr_valid_o || m.wr_copy_word_o || r->core__DOT__mv_len) return 11;
            for(int n=0;n<4;n++) {cycle(); if(m.wr_valid_o || m.wr_copy_word_o) return 12;}
            printf("RESET_OK phase=%d read=%u write=%u len=%u\n",wanted,
                r->core__DOT__mv_word_read,r->core__DOT__mv_word_write,r->core__DOT__mv_len);
            break;
        }
        cycle();
    }
    return found?0:13;
}
