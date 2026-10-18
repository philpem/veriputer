// Genuine boot POKE collides with physical reset on its actual bank-write edge.
#include "Vt425_top.h"
#include "ispy_reserved_observer.h"
#include <cassert>
#include <map>
#include <vector>
#include <fstream>
#include <iterator>

struct Mirror {
    std::map<uint32_t,uint32_t> words;
    void note_engine(uint32_t address,unsigned lanes,uint32_t data) {
        auto &word=words[address&~3u];
        for(unsigned lane=0;lane<4;lane++) if(lanes&(1u<<lane))
            word=(word&~(255u<<(8*lane)))|(data&(255u<<(8*lane)));
    }
};
int main(int argc,char**argv) {
    Verilated::commandArgs(argc,argv);
    const bool cpu_mode=argc>=2, move_mode=argc==3;
    Vt425_top dut;
    dut.clk_i=0;dut.rst_i=1;dut.boot_en_i=1;dut.bootfromrom_i=0;
    dut.boot_iptr_i=0x80000070;dut.memory_init_hold_i=0;dut.tick_i=0;
    dut.load_en_i=0;dut.load_widx_i=0;dut.load_data_i=0;
    dut.analyse_i=0;dut.errorin_i=0;dut.eventreq_i=0;
    dut.ext_mem_ready_i=0;dut.ext_mem_rdata_i=0;
    dut.link0_in_valid_i=0;dut.link0_in_d_i=0;dut.link0_out_ack_i=0;
    dut.link1_in_valid_i=0;dut.link1_in_d_i=0;dut.link1_out_ack_i=0;
    dut.link2_in_valid_i=0;dut.link2_in_d_i=0;dut.link2_out_ack_i=0;
    dut.link3_in_valid_i=0;dut.link3_in_d_i=0;dut.link3_out_ack_i=0;
    dut.eval();
    IspyReservedObserver observer;observer.resolve("TOP.t425_top");
    Mirror mirror;bool armed=false,collided=false;
    auto edge=[&]() {
        dut.clk_i=0;dut.eval();
        const bool engine_offered=observer.capture(dut.rst_i);
        if(armed && (cpu_mode ? observer.cpu_offered() : engine_offered)) {
            // External reset only. No CPU/RAM/register values are assigned.
            dut.rst_i=1;dut.eval();armed=false;collided=true;
            const bool physical_write=observer.capture(true);
            // A decode-time STNL offer cancels combinationally; an already
            // routed MOVE byte and a boot POKE can reach the ungated bank.
            assert(physical_write == (!cpu_mode || move_mode));
        }
        dut.clk_i=1;dut.eval();observer.apply(&mirror);
        dut.clk_i=0;dut.eval();
    };
    for(unsigned n=0;n<32;n++)edge();
    dut.rst_i=0;
    auto send=[&](unsigned byte) {
        dut.link0_in_d_i=byte;dut.link0_in_valid_i=1;
        for(unsigned guard=0;guard<10000;guard++) {
            dut.eval();bool ack=dut.link0_in_ack_o;edge();
            if(collided || ack) {dut.link0_in_valid_i=0;return;}
        }
        assert(false);
    };
    const uint32_t address=0x80000024,value=0x87654321;
    armed=true;
    if (cpu_mode) {
        std::ifstream file(argv[1],std::ios::binary);
        assert(file.good());
        std::vector<unsigned char> code((std::istreambuf_iterator<char>(file)),{});
        assert(!code.empty() && code.size()<=255);
        send(code.size());for(auto byte:code)if(!collided)send(byte);
    } else {
        send(0);
        for(unsigned lane=0;lane<4 && !collided;lane++)send(address>>(8*lane)&255);
        for(unsigned lane=0;lane<4 && !collided;lane++)send(value>>(8*lane)&255);
    }
    for(unsigned guard=0;guard<10000 && !collided;guard++)edge();
    assert(collided);
    for(unsigned n=0;n<32;n++)edge();
    dut.rst_i=0;collided=false;
    send(1);for(unsigned lane=0;lane<4;lane++)send(address>>(8*lane)&255);
    uint32_t actual=0;unsigned received=0;
    for(unsigned guard=0;guard<10000 && received<4;guard++) {
        dut.eval();const bool valid=dut.link0_out_valid_o;
        const unsigned byte=dut.link0_out_d_o;dut.link0_out_ack_i=valid;
        edge();if(valid)actual|=byte<<(8*received++);
    }
    const uint32_t expected=cpu_mode ? (move_mode ? 0x21 : 0) : value;
    assert(received==4 && actual==expected && mirror.words[address]==actual);
    std::puts(cpu_mode ? (move_mode ? "reserved CPU MOVE/reset actual-write observation PASS" :
                                          "reserved CPU STNL/reset cancellation PASS") :
                         "reserved POKE/reset actual-write observation PASS");
}
