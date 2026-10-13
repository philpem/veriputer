// Real parallel-link arrival after a selected low-priority branch commits.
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
    std::ifstream image(argv[1], std::ios::binary);
    std::vector<unsigned char> bytes((std::istreambuf_iterator<char>(image)), {});
    uint32_t trigger = strtoul(argv[2], nullptr, 0);
    Vt425_top m;
    m.memory_init_hold_i = 0;
    m.boot_iptr_i = 0x80000070; m.boot_en_i = 0; m.bootfromrom_i = 0;
    m.analyse_i = 0; m.errorin_i = 0; m.eventreq_i = 0; m.tick_i = 0;
    m.link0_in_valid_i = 0; m.link1_in_valid_i = 0;
    m.link2_in_valid_i = 0; m.link3_in_valid_i = 0;
    m.link0_out_ack_i = 0; m.link1_out_ack_i = 0;
    m.link2_out_ack_i = 0; m.link3_out_ack_i = 0;
    auto cycle = [&]() {
        m.clk_i = 0; m.eval(); m.clk_i = 1; m.eval(); m.clk_i = 0; m.eval();
    };
    m.rst_i = 1; m.load_en_i = 0; cycle();
    auto load = [&](uint32_t address, uint32_t data) {
        m.load_en_i = 1; m.load_widx_i = (address / 4) & 1023;
        m.load_data_i = data; cycle();
    };
    for (uint32_t a = 0x80000000; a < 0x80000070; a += 4) load(a, 0x80000000);
    for (size_t i = 0; i < bytes.size(); i += 4) {
        uint32_t data = 0;
        for (size_t j = 0; j < 4 && i + j < bytes.size(); ++j)
            data |= uint32_t(bytes[i + j]) << (8 * j);
        load(0x80000070 + i, data);
    }
    m.load_en_i = 0; m.rst_i = 0;
    bool fired = false, acknowledged = false;
    for (int c = 0; c < 3000; ++c) {
        m.link0_in_d_i = 0x5a;
        m.link0_in_valid_i = fired && !acknowledged;
        cycle();
        if (m.link0_in_ack_o && !acknowledged) {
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
