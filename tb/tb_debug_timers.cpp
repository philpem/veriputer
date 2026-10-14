// Real TIN waiters and a trace-independent external tick/event stimulus.
#include "Vt425_top.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <vector>

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    if (argc != 3) return 2;
    std::ifstream input(argv[1], std::ios::binary);
    std::vector<unsigned char> bytes((std::istreambuf_iterator<char>(input)), {});
    if (bytes.empty()) return 2;
    const unsigned queue = std::strtoul(argv[2], nullptr, 0);
    Vt425_top dut;
    dut.clk_i=0; dut.rst_i=1; dut.tick_i=0; dut.load_en_i=0;
    dut.boot_iptr_i=0x80000070; dut.boot_en_i=0; dut.bootfromrom_i=0;
    dut.memory_init_hold_i=0; dut.analyse_i=0; dut.errorin_i=0;
    dut.eventreq_i=0; dut.ext_mem_ready_i=0; dut.ext_mem_rdata_i=0;
    dut.link0_in_d_i=0; dut.link1_in_d_i=0;
    dut.link2_in_d_i=0; dut.link3_in_d_i=0;
    dut.link0_in_valid_i=0; dut.link1_in_valid_i=0;
    dut.link2_in_valid_i=0; dut.link3_in_valid_i=0;
    dut.link0_out_ack_i=0; dut.link1_out_ack_i=0;
    dut.link2_out_ack_i=0; dut.link3_out_ack_i=0;
    auto cycle=[&](){dut.clk_i=0;dut.eval();dut.clk_i=1;dut.eval();dut.clk_i=0;dut.eval();};
    cycle();
    auto load=[&](uint32_t address,uint32_t value){
        dut.load_en_i=1;dut.load_widx_i=(address/4)&1023;
        dut.load_data_i=value;cycle();
    };
    for(uint32_t address=0x80000000;address<0x80000070;address+=4)
        load(address,0x80000000);
    for(size_t offset=0;offset<bytes.size();offset+=4){
        uint32_t value=0;
        for(size_t lane=0;lane<4 && offset+lane<bytes.size();++lane)
            value|=uint32_t(bytes[offset+lane])<<(8*lane);
        load(0x80000070+offset,value);
    }
    dut.load_en_i=0;dut.rst_i=0;
    bool armed[2]={false,false}, enabled=false, woke=false, completed=false;
    unsigned ticks=0, tail=0;
    for(unsigned clock=0;clock<30000;++clock){
        dut.tick_i=armed[0] && armed[1];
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
        if(completed && ++tail==512) return 0;
    }
    std::fprintf(stderr,"timeout armed=%d/%d ticks=%u enabled=%d completed=%d\n",
                 armed[0],armed[1],ticks,enabled,completed);
    return 7;
}
