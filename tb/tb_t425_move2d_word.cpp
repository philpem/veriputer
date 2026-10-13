// Independent MOVE2D retirement, byte-write and actual RAM scoreboard probe.
#include "Vt425_top.h"
#include "Vt425_top___024root.h"
#include "Vt425_top_t425_top.h"
#include "Vt425_top_mem_core.h"
#include "verilated.h"
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <vector>
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); return 2; } } while (0)
int main(int argc, char **argv) {
    CHECK(argc == 2 || argc == 3);
    std::ifstream file(argv[1], std::ios::binary);
    CHECK(file.good());
    std::vector<uint8_t> image((std::istreambuf_iterator<char>(file)), {});
    CHECK(image.size() == 4096);
    const auto initial_image=image;
    const int reset_kind=argc==3 ? atoi(argv[2]) : 0;
    bool reset_done=false;
    Vt425_top d;
    d.memory_init_hold_i = 0;
    d.boot_iptr_i=0x80000070; d.boot_en_i=0; d.bootfromrom_i=0;
    d.analyse_i=0; d.errorin_i=0; d.eventreq_i=0; d.tick_i=0;
    d.link0_in_valid_i=0; d.link1_in_valid_i=0; d.link2_in_valid_i=0; d.link3_in_valid_i=0;
    d.link0_out_ack_i=0; d.link1_out_ack_i=0; d.link2_out_ack_i=0; d.link3_out_ack_i=0;
    auto edge=[&](){d.clk_i=1;d.eval();d.clk_i=0;d.eval();};
    auto reload=[&](){
        d.rst_i=1;d.tick_i=0;d.load_en_i=0;edge();
        for(unsigned a=0;a<4096;a+=4) {
            d.load_en_i=1;d.load_widx_i=a/4;
            d.load_data_i=uint32_t(initial_image[a]) | uint32_t(initial_image[a+1])<<8 |
                uint32_t(initial_image[a+2])<<16 | uint32_t(initial_image[a+3])<<24;
            edge();
        }
        d.load_en_i=0;d.rst_i=0;d.eval();
        image=initial_image;
    };
    reload();
    auto *r=d.rootp->t425_top;
    std::array<uint32_t,3> registers{};
    std::vector<std::array<uint32_t,3>> writes;
    int begin=-1, init_begin=-1;unsigned words=0,ticks=0,init_latency=0;bool old_error=false;
    for(unsigned cycle=0;cycle<100000;cycle++) {
        d.tick_i=cycle%20==0;d.eval();
        // Cancel before a coupled read, before its atomic write, or during
        // accurate row overhead. Reload and rerun to detect stale completion.
        if(begin>=0 && !reset_done &&
           ((reset_kind==1 && r->core__DOT__m2d_word_active && r->core__DOT__state==114) ||
            (reset_kind==2 && r->core__DOT__m2d_word_active && r->core__DOT__state==115) ||
            (reset_kind==3 && r->core__DOT__state==103 && r->core__DOT__m2d_row_pad!=0))) {
            reload();reset_done=true;begin=-1;init_begin=-1;
            words=0;ticks=0;writes.clear();
            CHECK(!d.wr_valid_o && !d.trace_valid_o);
            continue;
        }
        if(r->core__DOT__state==1 && r->core__DOT__body_en &&
           !r->core__DOT__decode_unit_blocked && r->core__DOT__dfn==15 &&
           r->core__DOT__op_now==0x5b) init_begin=cycle;
        if(r->core__DOT__state==1 && r->core__DOT__body_en &&
           !r->core__DOT__decode_unit_blocked && r->core__DOT__dfn==15 &&
           r->core__DOT__op_now>=0x5c && r->core__DOT__op_now<=0x5e) {
            CHECK(begin<0);begin=cycle;
            registers={r->core__DOT__areg,r->core__DOT__breg,r->core__DOT__creg};
            old_error=r->core__DOT__status_reg>>31;
        }
        if(d.tick_i) ticks++;
        edge();
        CHECK(r->core__DOT__clk0_r==ticks);
        CHECK(!d.error_o);
        if(d.trace_valid_o && d.trace_fn_o==15 && d.trace_op_o==0x5b) {
            CHECK(init_begin>=0);init_latency=cycle-init_begin+1;
        }
        if(d.wr_valid_o) {
            unsigned base=d.wr_addr_o & ~3u;
            for(unsigned lane=0;lane<4;lane++) if(d.wr_be_o & (1u<<lane)) {
                unsigned addr=base+lane, value=(d.wr_data_o>>(lane*8))&255;
                unsigned previous=addr>=0x80000000 && addr<0x80001000 ? image[addr&4095] : 0;
                if(begin>=0) writes.push_back({addr,previous,value});
                if(addr>=0x80000000 && addr<0x80001000) image[addr&4095]=value;
            }
            if(begin>=0 && d.wr_copy_word_o) words++;
        }
        if(begin>=0) {
            CHECK(r->core__DOT__areg==registers[0] && r->core__DOT__breg==registers[1] && r->core__DOT__creg==registers[2]);
            CHECK(bool(r->core__DOT__status_reg>>31)==old_error);
        }
        if(begin>=0 && d.trace_valid_o) {
            CHECK(!reset_kind || reset_done);
            CHECK(d.trace_fn_o==15 && d.trace_op_o>=0x5c && d.trace_op_o<=0x5e);
            CHECK(d.trace_a_o==registers[0] && d.trace_b_o==registers[1] && d.trace_c_o==registers[2]);
            CHECK((r->core__DOT__status_reg & ((1u<<9)|(1u<<3)))==0);
            printf("{\"init_latency\":%u,\"latency\":%u,\"words\":%u,\"regs\":[%u,%u,%u],\"error\":%u,\"writes\":[",init_latency,cycle-begin+1,words,d.trace_a_o,d.trace_b_o,d.trace_c_o,unsigned(old_error));
            for(unsigned i=0;i<writes.size();i++) printf("%s[%u,%u,%u]",i?",":"",writes[i][0],writes[i][1],writes[i][2]);
            printf("],\"memory\":[");
            for(unsigned a=0;a<4096;a++) printf("%s%u",a?",":"",unsigned(r->bram->mem[a/4]>>(8*(a%4)))&255);
            printf("]}\n");return 0;
        }
    }
    CHECK(false);
}
