// Real TIN waiters and a trace-independent external tick/event stimulus.
#include "Vt425_top.h"
#include "verilated.h"
#include "parallel_boot.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <vector>

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    if (argc != 3 && argc != 4) return 2;
    const unsigned queue = std::strtoul(argv[2], nullptr, 0);
    const unsigned tick_period = argc == 4 ? std::strtoul(argv[3], nullptr, 0) : 1;
    if (queue > 1 || tick_period == 0) return 2;
    Vt425_top dut;
    ParallelBoot boot;
    boot.load(argv[1]);
    dut.clk_i = 0; dut.rst_i = 1;
    boot.reset_inputs(dut);
    auto cycle = [&]() {
        dut.clk_i = 0; dut.eval(); dut.clk_i = 1; dut.eval();
        dut.clk_i = 0; dut.eval();
        if (!dut.rst_i) boot.observe(dut);
    };
    cycle();
    dut.rst_i = 0;
    // The existing physical stimulus supplies no ticks before both TIN
    // waiters are armed. Bootstrap obeys that same policy, with no clock reset.
    boot.run(dut, [&]() { dut.tick_i = 0; cycle(); });
    bool armed[2]={false,false}, enabled=false, woke=false, completed=false;
    unsigned ticks=0, tail=0;
    for(unsigned clock=0;clock<30000;++clock){
        dut.tick_i=armed[0] && armed[1] && clock % tick_period == 0;
        if(dut.tick_i && ticks==1024 && !woke){
            // No waiter has run in the entire independently timed overdue
            // interval. Wake the controller through the real Event channel.
            std::printf("DISABLED %u %u\n",dut.timer_hi_o,dut.timer_lo_o);
            dut.eventreq_i=1;woke=true;
        }
        cycle();
        if(dut.tick_i) ++ticks;
        if(dut.eventack_o) dut.eventreq_i=0;
        if(dut.wr_valid_o){
            const uint32_t address=dut.wr_addr_o, value=dut.wr_data_o;
            if(address==0x80000024 || address==0x80000028){
                const unsigned slot=(address-0x80000024)/4;
                if(value!=0x80000000) armed[slot]=true;
                else if(armed[slot]){
                    std::printf("CLEAR %08x\n",address);
                    if(!enabled || slot!=queue) return 3;
                }
            }
            if(address==0x80000f20 || address==0x80000f24){
                std::printf("MARK %08x %08x\n",address,value);
                if(!enabled || address!=(queue==0?0x80000f20u:0x80000f24u)) return 4;
                completed=true;
            }
        }
        if(dut.trace_valid_o && dut.trace_fn_o==15 &&
           (dut.trace_op_o==0x7c || dut.trace_op_o==0x7d)){
            if(!woke || ticks<1024 || dut.trace_op_o!=0x7c+queue) return 5;
            std::printf("ENABLE %x\n",dut.trace_op_o);enabled=true;
        }
        if(dut.error_o) return 6;
        // Keep the disabled peer overdue for another 512 physical ticks.
        if(completed && dut.tick_i && ++tail==512) return 0;
    }
    std::fprintf(stderr,"timeout armed=%d/%d ticks=%u enabled=%d completed=%d\n",
                 armed[0],armed[1],ticks,enabled,completed);
    return 7;
}
