#include "Vt425_top.h"
#include "verilated.h"
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
#define CHECK(c) do { if (!(c)) { std::fprintf(stderr,"line %d: %s\n",__LINE__,#c); return 2; } } while(0)
struct Sim {
    Vt425_top d;
    Sim() { d.memory_init_hold_i = 0; }
    unsigned cycles=0, starts=0, marker=0, boot_channel=0;
    std::array<unsigned,4> acks{};
    std::vector<uint32_t> entry_c;
    CData &valid(unsigned n) { return *std::array<CData*,4>{&d.link0_in_valid_i,&d.link1_in_valid_i,&d.link2_in_valid_i,&d.link3_in_valid_i}[n]; }
    CData &data(unsigned n) { return *std::array<CData*,4>{&d.link0_in_d_i,&d.link1_in_d_i,&d.link2_in_d_i,&d.link3_in_d_i}[n]; }
    bool ack(unsigned n) { d.eval(); return std::array<unsigned,4>{d.link0_in_ack_o,d.link1_in_ack_o,d.link2_in_ack_o,d.link3_in_ack_o}[n]; }
    void tick() {
        d.clk_i=0; d.eval();
        for(unsigned n=0;n<4;n++) if(ack(n)) acks[n]++;
        d.clk_i=1; d.eval(); cycles++;
        if(d.trace_valid_o) {
            if(d.trace_fn_o==15 && d.trace_op_o==0x1ff) starts++;
            if(d.trace_pc_o==0x80000070) entry_c.push_back(d.trace_c_o);
        }
        if(d.wr_valid_o) {
            if(d.wr_addr_o==0x80000f30) boot_channel=d.wr_data_o;
            if(d.wr_addr_o==0x80000f34) marker=d.wr_data_o;
        }
        d.clk_i=0; d.eval();
    }
    bool send(unsigned link,unsigned byte) {
        valid(link)=1; data(link)=byte; d.eval();
        for(unsigned n=0;n<20000;n++) {
            if(ack(link)) { tick(); valid(link)=0; d.eval(); return true; }
            tick();
        }
        return false;
    }
};
int main(int argc,char **argv) {
    Verilated::commandArgs(argc,argv);
    CHECK(argc==2);
    FILE *f=std::fopen(argv[1],"rb"); CHECK(f);
    std::vector<unsigned char> program; int b;
    while((b=std::fgetc(f))!=EOF) program.push_back(b);
    std::fclose(f); CHECK(program.size()>1 && program.size()<256);
    Sim s; s.d.rst_i=1; s.d.boot_en_i=1; s.d.load_en_i=0;
    for(unsigned n=0;n<4;n++) { s.valid(n)=0; s.data(n)=0; }
    s.tick(); s.d.rst_i=0; s.tick();
    // Link3 wins before Link0's control arrives, then its START-only program
    // is loaded. Link0 keeps its count byte stable until the accepting edge.
    CHECK(s.send(3,3));
    s.valid(0)=1; s.data(0)=program.size(); s.d.eval();
    for(unsigned byte: {0x21u,0x2fu,0xffu}) {
        CHECK(s.send(3,byte));
        CHECK(s.acks[0]==0); // retention during first bootstrap sends no ACK.
    }
    for(unsigned n=0;n<20000 && !s.ack(0);n++) s.tick();
    std::printf("before_second_boot cycles=%u starts=%u loser_acks=%u ready_ack=%u\n",s.cycles,s.starts,s.acks[0],s.ack(0));
    CHECK(s.starts==1);
    CHECK(s.ack(0)); // software START must poll the already-received byte.
    s.tick(); s.valid(0)=0; s.d.eval(); CHECK(s.acks[0]==1);
    for(unsigned byte: program) CHECK(s.send(0,byte));
    for(unsigned n=0;n<20000 && !s.d.halted_o;n++) s.tick();
    std::printf("result marker=%08x C=%08x ack0=%u ack3=%u entries=%zu\n",s.marker,s.boot_channel,s.acks[0],s.acks[3],s.entry_c.size());
    CHECK(s.d.halted_o && !s.d.error_o);
    CHECK(s.acks[0]==program.size()+1 && s.acks[3]==4);
    CHECK(s.entry_c==std::vector<uint32_t>({0x8000001c,0x80000010}));
    CHECK(s.boot_channel==0x80000010 && s.marker==0x11223344);
    return 0;
}
