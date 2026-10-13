// Dynamic event/link driver. Stimuli are trace-indexed or copy-write-indexed.
#include "Vt425_top.h"
#include "Vt425_top___024root.h"
#include "Vt425_top_t425_top.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <vector>
#include <fstream>
#include <iterator>
int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    if (argc < 3) return 2;
    std::ifstream f(argv[1], std::ios::binary);
    std::vector<unsigned char> b((std::istreambuf_iterator<char>(f)), {});
    int trigger = atoi(argv[2]); // raise after this many committed instructions
    int drop = argc > 3 ? atoi(argv[3]) : -1;
    int rise = argc > 4 ? atoi(argv[4]) : -1;
    int copy_trigger = argc > 5 ? atoi(argv[5]) : -1;
    bool link = argc > 6 && atoi(argv[6]);
    int cycle_drop = argc > 7 ? atoi(argv[7]) : -1;
    int cycle_rise = argc > 8 ? atoi(argv[8]) : -1;
    Vt425_top m;
    m.memory_init_hold_i = 0;
    m.boot_iptr_i=0x80000070; m.boot_en_i=0; m.bootfromrom_i=0;
    m.analyse_i=0; m.errorin_i=0; m.eventreq_i=0; m.tick_i=0;
    m.link0_in_valid_i=0; m.link1_in_valid_i=0; m.link2_in_valid_i=0; m.link3_in_valid_i=0;
    m.link0_out_ack_i=0; m.link1_out_ack_i=0; m.link2_out_ack_i=0; m.link3_out_ack_i=0;
    auto cycle=[&](){m.clk_i=0;m.eval();m.clk_i=1;m.eval();m.clk_i=0;m.eval();};
    m.rst_i=1; m.load_en_i=0; cycle();
    auto load=[&](uint32_t a,uint32_t d){m.load_en_i=1;m.load_widx_i=(a/4)&1023;m.load_data_i=d;cycle();};
    for(uint32_t a=0x80000000;a<0x80000070;a+=4)load(a,0x80000000);
    for(size_t i=0;i<b.size();i+=4){uint32_t d=0;for(size_t j=0;j<4&&i+j<b.size();j++)d|=uint32_t(b[i+j])<<(8*j);load(0x80000070+i,d);}
    for(uint32_t i=0;i<128;i+=4)load(0x80000500+i,
        i | ((i+1)<<8) | ((i+2)<<16) | ((i+3)<<24));
    m.load_en_i=0;m.rst_i=0;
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
