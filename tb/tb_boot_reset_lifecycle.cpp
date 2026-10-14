// Observe reset hold/release while all executable images arrive through Link0.
#include "Vboot_reset_lifecycle_dut.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <vector>
int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    if (argc != 5) return 2;
    std::ifstream f(argv[1], std::ios::binary), g(argv[2], std::ios::binary);
    std::vector<uint8_t> first((std::istreambuf_iterator<char>(f)), {}), probe((std::istreambuf_iterator<char>(g)), {});
    if (first.size() < 2 || first.size() > 255 || probe.size() < 2 || probe.size() > 255) return 2;
    const bool polling = !strcmp(argv[3], "polling");
    const bool stopped = !strcmp(argv[3], "stopped");
    const bool empty = !strcmp(argv[3], "empty");
    const bool analyse = atoi(argv[4]);
    Vboot_reset_lifecycle_dut m;
    m.clk_i = 0; m.rst_i = 1; m.load_en_i = 0;
    m.boot_en_i = 1; m.boot_iptr_i = 0x80000070u; m.bootfromrom_i = 0;
    m.analyse_i = 0; m.errorin_i = 0; m.eventreq_i = 0; m.tick_i = 0;
    m.link0_in_d_i = 0; m.link0_in_valid_i = 0; m.link0_out_ack_i = 0;
    m.link1_in_d_i = 0; m.link1_in_valid_i = 0; m.link1_out_ack_i = 0;
    m.link2_in_d_i = 0; m.link2_in_valid_i = 0; m.link2_out_ack_i = 0;
    m.link3_in_d_i = 0; m.link3_in_valid_i = 0; m.link3_out_ack_i = 0;
    unsigned cycles = 0;
    auto check = [](bool ok) { if (!ok) throw 5; };
    auto clock = [&]() {
        if (++cycles > 30000) throw 3;
        m.clk_i = 0; m.eval(); m.clk_i = 1; m.eval(); m.clk_i = 0; m.eval();
        if (m.error_o || Verilated::gotFinish()) throw 4;
    };
    auto send = [&](uint8_t byte) {
        m.link0_in_d_i = byte; m.link0_in_valid_i = 1; m.eval();
        while (!m.link0_in_ack_o) clock();
        clock(); m.link0_in_valid_i = 0; m.eval();
    };
    auto load = [&](const std::vector<uint8_t> &image) {
        send(uint8_t(image.size())); for (auto byte : image) send(byte);
    };
    try {
        for (unsigned i = 0; i < 32; ++i) clock();
        m.rst_i = 0; m.eval(); load(first);
        uint32_t expected_i = 0, caller_w = 0;
        if (polling) {
            while (!(m.trace_valid_o && m.trace_fn_o == 15 && m.trace_op_o == 0x1ff)) clock();
            caller_w = m.trace_wptr_o | 1u;
            expected_i = 0x80000070u + uint32_t(first.size());
            while (m.boot_done_o) clock();
            for (unsigned i = 0; i < 4; ++i) clock();
            check(m.debug_i_o == expected_i && m.debug_w_o == 0x80000071u);
        } else if (empty) {
            while (!(m.trace_valid_o && m.trace_fn_o == 15 && m.trace_op_o == 0x15)) clock();
            expected_i = 0x80000070u + uint32_t(first.size());
            caller_w = m.trace_wptr_o | 1u;
            while (!m.halted_o) clock();
            check(m.debug_i_o == expected_i && m.debug_w_o == 0x80000001u);
        } else {
            while (!(m.trace_valid_o && m.trace_fn_o == 0)) clock();
            // The authored terminal branch is nfix0,j14: a two-byte j -2.
            expected_i = m.trace_pc_o + 2u + m.trace_op_o;
            caller_w = m.trace_wptr_o | 1u;
            if (stopped) {
                m.analyse_i = 1;
                while (!m.halted_o) clock();
                check(m.debug_i_o == expected_i && m.debug_w_o == caller_w);
            }
        }
        // Capture only values produced by the running RTL before reset.
        const uint32_t held_a = m.debug_a_o, held_b = m.debug_b_o;
        const uint32_t expected_w = polling ? 0x80000071u : (empty ? 0x80000001u : caller_w);
        // For the already stopped case dropping Analyse without reset is
        // undefined; drive the desired Analyse/reset pair on the same edge.
        m.analyse_i = analyse; m.rst_i = 1;
        for (unsigned i = 0; i < 17; ++i) {
            clock();
            check(m.debug_i_o == expected_i && m.debug_w_o == expected_w);
            check(m.debug_a_o == held_a && m.debug_b_o == held_b);
            check(!m.trace_valid_o && !m.debug_fetch_o);
        }
        m.rst_i = 0; clock();
        check(m.debug_a_o == expected_i && m.debug_b_o == expected_w);
        check(m.debug_i_o == expected_i && m.debug_w_o == 0x80000071u);
        check(m.errorpin_o == analyse && m.debug_j0_o == analyse);
        for (unsigned i = 0; i < 19; ++i) {
            clock();
            check(!m.trace_valid_o && m.debug_i_o == expected_i);
            check(m.debug_a_o == expected_i && m.debug_b_o == expected_w);
        }
        m.analyse_i = 0;
        load(probe);
        while (!m.trace_valid_o) clock();
        // The first probe opcode is STL1: it must store the retained A,
        // then expose B in the trace. Neither a stale fetch nor a skipped
        // opcode may hide behind a later successful memory dump.
        check(m.trace_pc_o == 0x80000070u && m.trace_fn_o == 13 && m.trace_op_o == 1);
        check(m.trace_a_o == expected_w && m.trace_b_o == 0x80000010u);
        printf("HELD %08x %08x CALLER %08x FLAGS %u FIRST_OPCODE_OK\n",
               expected_i, expected_w, caller_w, unsigned(analyse));
        m.final();
    } catch (int result) {
        fprintf(stderr, "lifecycle failure state=%u I=%08x W=%08x A=%08x B=%08x cycles=%u\n",
                unsigned(m.debug_state_o), unsigned(m.debug_i_o), unsigned(m.debug_w_o),
                unsigned(m.debug_a_o), unsigned(m.debug_b_o), cycles);
        m.final(); return result;
    }
    return 0;
}
