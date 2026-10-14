// Execute START, then assert ordinary external reset on the very next edge,
// while the core's internal START pulse is still pending. A second genuine
// link bootstrap stores A/B and probes the flags through CPU instructions.
#include "Vt425_top.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    if (argc != 3) return 2;
    std::ifstream f(argv[1], std::ios::binary), g(argv[2], std::ios::binary);
    std::vector<uint8_t> first((std::istreambuf_iterator<char>(f)), {});
    std::vector<uint8_t> probe((std::istreambuf_iterator<char>(g)), {});
    if (first.size() < 2 || first.size() > 255 || probe.size() < 2 || probe.size() > 255) return 2;
    Vt425_top m;
    m.memory_init_hold_i = 0;
    m.clk_i = 0; m.rst_i = 1; m.load_en_i = 0;
    m.boot_en_i = 1; m.boot_iptr_i = 0x80000070u; m.bootfromrom_i = 0;
    m.analyse_i = 0; m.errorin_i = 0; m.eventreq_i = 0; m.tick_i = 0;
    m.link0_in_d_i = 0; m.link0_in_valid_i = 0; m.link0_out_ack_i = 0;
    m.link1_in_d_i = 0; m.link1_in_valid_i = 0; m.link1_out_ack_i = 0;
    m.link2_in_d_i = 0; m.link2_in_valid_i = 0; m.link2_out_ack_i = 0;
    m.link3_in_d_i = 0; m.link3_in_valid_i = 0; m.link3_out_ack_i = 0;
    unsigned cycles = 0, stores = 0;
    uint32_t expected_context[2] = {0, 0};
    bool capture = false;
    auto clock = [&]() {
        if (++cycles > 20000) throw 3;
        m.clk_i = 0; m.eval();
        m.clk_i = 1; m.eval();
        if (m.error_o || Verilated::gotFinish()) throw 4;
        if (capture && m.wr_valid_o) {
            printf("STORE %u %08x\n", stores, uint32_t(m.wr_data_o));
            const uint32_t expected = stores < 2 ? expected_context[stores] : 0;
            if (m.wr_data_o != expected || m.wr_be_o != 15) throw 5;
            ++stores;
        }
        m.clk_i = 0; m.eval();
    };
    auto send = [&](uint8_t byte) {
        m.link0_in_d_i = byte; m.link0_in_valid_i = 1; m.eval();
        while (!m.link0_in_ack_o) clock();
        clock(); m.link0_in_valid_i = 0; m.eval();
    };
    auto load = [&](const std::vector<uint8_t> &image) {
        send(uint8_t(image.size()));
        for (auto byte : image) send(byte);
    };
    try {
        for (unsigned i = 0; i < 32; ++i) clock();
        m.rst_i = 0; m.eval();
        load(first);
        while (!(m.trace_valid_o && m.trace_fn_o == 15 && m.trace_op_o == 0x1ff)) clock();
        expected_context[0] = 0x80000070u + uint32_t(first.size());
        expected_context[1] = m.trace_wptr_o | 1u;
        // There has been no intervening edge since START committed.
        m.rst_i = 1;
        clock();
        m.rst_i = 0; m.eval();
        capture = true;
        load(probe);
        while (stores < 4) clock();
        m.final();
        puts("EXTERNAL_RESET_WON");
    } catch (int result) {
        fprintf(stderr, "reset collision failed after %u cycles, %u stores\n", cycles, stores);
        m.final(); return result;
    }
    return 0;
}
