// Real parallel-link arrival after a selected low-priority branch commits.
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
    if (argc != 3) return 2;
    std::ifstream image(argv[1], std::ios::binary);
    std::vector<unsigned char> bytes((std::istreambuf_iterator<char>(image)), {});
    uint32_t trigger = strtoul(argv[2], nullptr, 0);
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
    bool fired = false, acknowledged = false;
    for (int c = 0; c < 3000; ++c) {
        m.link0_in_d_i = 0x5a;
        m.link0_in_valid_i = fired && !acknowledged;
        m.eval();
        const bool accepted = m.link0_in_valid_i && m.link0_in_ack_o;
        cycle();
        if (accepted && !acknowledged) {
            acknowledged = true; printf("ACK\n");
        }
        if (m.wr_valid_o)
            printf("W %08x %08x %x\n", m.wr_addr_o, m.wr_data_o, m.wr_be_o);
        if (m.trace_valid_o) {
            printf("T %08x %x %x %08x %08x %08x %08x\n", m.trace_pc_o,
                   m.trace_fn_o, m.trace_op_o, m.trace_a_o, m.trace_b_o,
                   m.trace_c_o, m.trace_wptr_o);
            if (!fired && m.trace_pc_o == trigger && m.trace_wptr_o != 0x80000d00) {
                fired = true; printf("FIRE\n");
            }
        }
        if (m.error_o) return 5;
    }
    return fired && acknowledged ? 0 : 6;
}
