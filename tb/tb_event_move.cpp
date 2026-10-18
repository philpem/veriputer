// Dynamic event/link driver. Stimuli are trace-indexed or copy-write-indexed.
#include "Vt425_top.h"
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
    std::ifstream f(argv[1], std::ios::binary);
    std::vector<unsigned char> b((std::istreambuf_iterator<char>(f)), {});
    int trigger = atoi(argv[2]); // raise after this many committed instructions
    int drop = argc > 3 ? atoi(argv[3]) : -1;
    int rise = argc > 4 ? atoi(argv[4]) : -1;
    int copy_trigger = argc > 5 ? atoi(argv[5]) : -1;
    bool link = argc > 6 && atoi(argv[6]);
    int cycle_drop = argc > 7 ? atoi(argv[7]) : -1;
    int cycle_rise = argc > 8 ? atoi(argv[8]) : -1;
    int zero_mask = argc > 9 ? atoi(argv[9]) : -1;
    Vt425_top m;
    ParallelBoot boot(3); // Link0 remains the channel under test.
    boot.load(argv[1]);
    m.clk_i = 0;
    m.rst_i = 1;
    boot.reset_inputs(m);
    auto cycle = [&]() {
        m.clk_i = 0; m.eval(); m.clk_i = 1; m.eval(); m.clk_i = 0; m.eval();
        if (!m.rst_i) boot.observe(m);
    };
    cycle();
    m.rst_i = 0;
    boot.run(m, cycle);
    // Counters below start at the verified software-setup/body boundary.
    // Hardware clocks are left running throughout boot and body execution.
    int commits=0,copies=0; bool fired=false,link_done=false;
    for(int c=0;c<30000;c++){
        bool req=(trigger>=0 && commits>=trigger);
        if(drop>=0&&commits>=drop)req=false;
        if(rise>=0&&commits>=rise)req=true;
        if(copy_trigger>=0&&copies>=copy_trigger)fired=true;
        if(copy_trigger>=0)req=fired;
        if(cycle_drop>=0 && c>=cycle_drop)req=false;
        if(cycle_rise>=0 && c>=cycle_rise)req=true;
        m.eventreq_i=link?0:req;
        m.link0_in_d_i=0x5a; m.link0_in_valid_i=link && req && !link_done;
        m.eval();
        const bool accepted = m.link0_in_valid_i && m.link0_in_ack_o;
        cycle();
        if(accepted)link_done=true;
        if(m.wr_valid_o){
            // A copied word represents ordered byte writes, matching the
            // trace contract and byte-indexed wake stimulus.
            if(m.wr_copy_word_o) {
                for(unsigned lane=0;lane<4;lane++) if(m.wr_be_o & (1u<<lane)) {
                    printf("W %08x %08x %x\n",m.wr_addr_o,
                           m.wr_data_o & (0xffu<<(8*lane)),1u<<lane);
                    if(m.wr_addr_o>=0x80000600&&m.wr_addr_o<0x80000700)copies++;
                }
            } else {
                printf("W %08x %08x %x\n",m.wr_addr_o,m.wr_data_o,m.wr_be_o);
                if(m.wr_addr_o>=0x80000600&&m.wr_addr_o<0x80000700)copies++;
            }
        }
        printf("P %d %d %d %d %d\n",c,commits,m.eventreq_i,m.eventwaiting_o,m.eventack_o);
        if(m.trace_valid_o){printf("T %08x %x %x %08x %08x %08x %08x\n",m.trace_pc_o,m.trace_fn_o,m.trace_op_o,m.trace_a_o,m.trace_b_o,m.trace_c_o,m.trace_wptr_o);commits++;}
        if(m.error_o)return 5;
    }
    return 0;
}
