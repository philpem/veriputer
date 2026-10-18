// Genuine physical boot POKE/PEEK, including RAM acceptance/reset boundaries.
#include "Vt425_top.h"
#include "ispy_ram_observer.h"
#include <cassert>
#include <cstdio>
#include <map>
struct Mirror {
    std::map<uint32_t,uint32_t> words;
    unsigned events=0;
    void note_engine(uint32_t address,unsigned lanes,uint32_t data) {
        ++events;auto &word=words[address&~3u];
        for(unsigned lane=0;lane<4;lane++)if(lanes&(1u<<lane))
            word=(word&~(255u<<(8*lane)))|(data&(255u<<(8*lane)));
    }
};
int main(int argc,char **argv) {
    Verilated::commandArgs(argc,argv);
    Vt425_top d; IspyRamObserver observer; Mirror mirror;
    d.clk_i=0;d.rst_i=1;d.bootfromrom_i=0;d.memory_init_hold_i=0;
    d.tick_i=d.analyse_i=d.errorin_i=d.eventreq_i=0;
    d.ext_mem_ready_i=0;d.ext_mem_rdata_i=0;
    d.link0_in_valid_i=d.link1_in_valid_i=d.link2_in_valid_i=d.link3_in_valid_i=0;
    d.link0_in_d_i=d.link1_in_d_i=d.link2_in_d_i=d.link3_in_d_i=0;
    d.link0_out_ack_i=d.link1_out_ack_i=d.link2_out_ack_i=d.link3_out_ack_i=0;
    d.eval();observer.resolve("TOP.t425_top");
    unsigned reset_mode=0;bool collided=false;
    auto edge=[&]() {
        d.clk_i=0;d.eval();bool accepted=observer.capture(d.rst_i);
        if(reset_mode==1 && accepted) {
            d.rst_i=1;d.eval();assert(!observer.capture(true));
            reset_mode=0;collided=true;accepted=false;
        }
        d.clk_i=1;d.eval();observer.apply(&mirror);
        if(reset_mode==2 && accepted) {
            // This write was physically accepted; reset cancels only its response.
            d.rst_i=1;reset_mode=0;collided=true;
        }
        d.clk_i=0;d.eval();
        // POKE/PEEK never start the CPU or emit logical CPU write records.
        assert(!d.trace_valid_o && !d.wr_valid_o);
    };
    auto reset=[&]() {
        d.rst_i=1;d.link0_in_valid_i=0;d.link0_out_ack_i=0;
        for(unsigned n=0;n<32;n++)edge();
        d.rst_i=0;collided=false;
    };
    reset();
    auto send=[&](unsigned byte) {
        d.link0_in_d_i=byte;d.link0_in_valid_i=1;
        for(unsigned n=0;n<10000;n++) {
            d.eval();bool ack=d.link0_in_ack_o;edge();
            if(ack||collided){d.link0_in_valid_i=0;return;}
        }
        assert(false);
    };
    auto poke=[&](uint32_t address,uint32_t data) {
        send(0);
        for(unsigned i=0;i<4&&!collided;i++)send((address>>(8*i))&255);
        for(unsigned i=0;i<4&&!collided;i++)send((data>>(8*i))&255);
        for(unsigned n=0;n<40&&!collided;n++)edge();
    };
    auto peek=[&](uint32_t address) {
        send(1);for(unsigned i=0;i<4;i++)send((address>>(8*i))&255);
        uint32_t value=0;unsigned count=0;
        for(unsigned n=0;n<10000&&count<4;n++) {
            d.eval();bool valid=d.link0_out_valid_o;unsigned byte=d.link0_out_d_o;
            d.link0_out_ack_i=valid;edge();if(valid)value|=byte<<(8*count++);
        }
        d.link0_out_ack_i=0;assert(count==4);return value;
    };
    poke(0x80000400,0x11223344);
    assert(mirror.events==1 && peek(0x80000400)==0x11223344);
    assert(mirror.words[0x80000400]==0x11223344);
    unsigned before=mirror.events;
    poke(0x80001000,0xdeadbeef);
    assert(peek(0x80001000)==0 && mirror.events==before);
    assert(mirror.words.count(0x80001000)==0);
    reset_mode=1;poke(0x80000400,0xaabbccdd);
    for(unsigned n=0;n<10000&&!collided;n++)edge();assert(collided);
    assert(mirror.events==before);reset();
    assert(peek(0x80000400)==0x11223344 && mirror.words[0x80000400]==0x11223344);
    reset_mode=2;poke(0x80000400,0x87654321);
    for(unsigned n=0;n<10000&&!collided;n++)edge();assert(collided);
    assert(mirror.events==before+1);reset();
    assert(peek(0x80000400)==0x87654321 && mirror.words[0x80000400]==0x87654321);
    assert(mirror.words.count(0x80001000)==0);
    std::puts("real boot RAM POKE/PEEK/reset/external exclusion PASS");
}
