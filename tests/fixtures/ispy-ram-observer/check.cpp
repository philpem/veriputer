// Standalone functional-port stimulus; observer resolves actual mem_core wires.
#include "Vispy_ram_observer_dut.h"
#include "ispy_ram_observer.h"
#include <cassert>
#include <cstdio>
#include <map>
struct Mirror {
    std::map<uint32_t,uint32_t> words;
    unsigned events=0;
    void merge(uint32_t address,unsigned lanes,uint32_t data) {
        auto &word=words[address&~3u];
        for(unsigned lane=0;lane<4;lane++) if(lanes&(1u<<lane))
            word=(word&~(255u<<(8*lane)))|(data&(255u<<(8*lane)));
    }
    void note_engine(uint32_t address,unsigned lanes,uint32_t data) {
        ++events; merge(address,lanes,data);
    }
};
int main(int argc,char **argv) {
    Verilated::commandArgs(argc,argv);
    Vispy_ram_observer_dut d;
    IspyRamObserver observer; Mirror mirror;
    d.clk_i=0;d.rst_i=1;
    d.cpu_ram_addr_i=d.eng_mem_addr_i=d.fetch_addr_i=0x80000000u;
    d.cpu_ram_re_i=d.cpu_ram_we_i=d.cpu_ram_fre_i=d.cpu_ram_fwe_i=0;
    d.cpu_ram_be_i=15;d.cpu_ram_wdata_i=0;
    d.eng_mem_req_i=d.eng_mem_wr_i=d.fetch_re_i=0;
    d.eng_mem_wbe_i=15;d.eng_mem_wdata_i=0;
    d.eval();observer.resolve("TOP.ispy_ram_observer_dut");
    auto edge=[&]() {
        d.clk_i=0;d.eval();bool accepted=observer.capture(d.rst_i);
        d.clk_i=1;d.eval();observer.apply(&mirror);
        unsigned events=mirror.events;observer.apply(&mirror);assert(mirror.events==events);
        d.clk_i=0;d.eval();return accepted;
    };
    auto read=[&](uint32_t address) {
        d.cpu_ram_addr_i=address;d.cpu_ram_fre_i=1;edge();
        d.cpu_ram_fre_i=0;return uint32_t(d.cpu_ram_rdata_o);
    };
    auto offer=[&](uint32_t address,uint32_t data,unsigned lanes) {
        d.eng_mem_addr_i=address;d.eng_mem_wdata_i=data;d.eng_mem_wbe_i=lanes;
        d.eng_mem_req_i=d.eng_mem_wr_i=1;
    };
    auto finish=[&]() {
        // Request remains offered through the response edge, with no duplicate.
        unsigned events=mirror.events;assert(!edge());assert(mirror.events==events);
        d.eng_mem_req_i=d.eng_mem_wr_i=0;edge();
    };
    edge();d.rst_i=0;
    offer(0x80000000,0x11223344,15);assert(edge());finish();
    assert(mirror.events==1 && read(0x80000000)==0x11223344);
    // Unaligned address still writes only selected lanes of its containing word.
    offer(0x80000003,0xaabbccdd,10);assert(edge());finish();
    assert(read(0x80000000)==0xaa22cc44 && mirror.words[0x80000000]==0xaa22cc44);
    // CPU fast read defeats same-word engine write, even for multiple cycles.
    d.cpu_ram_addr_i=0x80000000;d.cpu_ram_fre_i=1;
    offer(0x80000000,0x87654321,15);unsigned before=mirror.events;
    for(unsigned n=0;n<3;n++)assert(!edge());
    assert(mirror.events==before && d.cpu_ram_rdata_o==0xaa22cc44);
    d.cpu_ram_fre_i=0;assert(edge());finish();
    assert(mirror.events==before+1 && read(0x80000000)==0x87654321);
    // Cancel another collision by actual reset before any acceptance.
    d.cpu_ram_fre_i=1;offer(0x80000000,0xdeadbeef,15);before=mirror.events;
    assert(!edge());d.rst_i=1;assert(!edge());
    d.eng_mem_req_i=d.eng_mem_wr_i=d.cpu_ram_fre_i=0;
    edge();d.rst_i=0;edge();
    assert(mirror.events==before && read(0x80000000)==0x87654321);
    // Accepted data survives reset even when its pending response is canceled.
    offer(0x80000000,0x01020304,15);before=mirror.events;assert(edge());
    d.rst_i=1;assert(!edge());assert(!d.eng_mem_ready_o);
    d.eng_mem_req_i=d.eng_mem_wr_i=0;d.rst_i=0;edge();
    assert(mirror.events==before+1 && read(0x80000000)==0x01020304);
    // A reset coincident with the initial offer must reject that write entirely.
    offer(0x80000000,0xffffffff,15);before=mirror.events;d.rst_i=1;assert(!edge());
    d.eng_mem_req_i=d.eng_mem_wr_i=0;d.rst_i=0;edge();
    assert(mirror.events==before && read(0x80000000)==0x01020304);
    // Disjoint byte masks do not bypass same-word collision arbitration.
    d.cpu_ram_fwe_i=1;d.cpu_ram_be_i=10;d.cpu_ram_wdata_i=0xaabbccdd;
    offer(0x80000000,0x11223344,5);before=mirror.events;assert(!edge());
    mirror.merge(0x80000000,10,0xaabbccdd);d.cpu_ram_fwe_i=0;
    assert(edge());finish();
    assert(mirror.events==before+1 && read(0x80000000)==0xaa22cc44);
    // Routed CPU read also wins; afterward the held engine write retries.
    d.cpu_ram_re_i=1;offer(0x80000000,0x12345678,15);assert(!edge());
    d.cpu_ram_re_i=0;assert(edge());finish();assert(read(0x80000000)==0x12345678);
    // Different-word CPU and engine writes both reach physical memory.
    d.cpu_ram_addr_i=0x80000004;d.cpu_ram_fwe_i=1;
    d.cpu_ram_be_i=15;d.cpu_ram_wdata_i=0xcafebabe;
    offer(0x80000000,0x55667788,15);assert(edge());
    mirror.merge(0x80000004,15,0xcafebabe);d.cpu_ram_fwe_i=0;finish();
    assert(read(0x80000004)==0xcafebabe && read(0x80000000)==0x55667788);
    // Zero enables are accepted no-ops; identical consecutive transfers remain distinct.
    offer(0x80000000,0xffffffff,0);before=mirror.events;assert(edge());finish();
    assert(mirror.events==before+1 && read(0x80000000)==0x55667788);
    before=mirror.events;
    for(unsigned n=0;n<2;n++){offer(0x80000000,0x55667788,15);assert(edge());finish();}
    assert(mirror.events==before+2);
    assert(mirror.words[0x80000000]==read(0x80000000));
    assert(mirror.words[0x80000004]==read(0x80000004));
    std::puts("RAM actual acceptance/reset/collision/lanes/held/identical PASS");
}
