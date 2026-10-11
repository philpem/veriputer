// A synchronous host producer: outputs change only AFTER the ACK edge.
#include "Vboot_serial_retirement_dut.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <vector>

static void require(bool ok, const char *message) {
    if (!ok) { std::fprintf(stderr, "%s\n", message); std::exit(1); }
}
int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    Vboot_serial_retirement_dut m;
    const std::vector<int> commands = {
        1, 0, 15, 0, 128, 1, 4, 15, 0, 128, 2, 0x41, 0x42, 0x99
    };
    const std::vector<int> expected = {0x2d, 0x96, 0x4b, 0xe1, 0x5f, 0xa0, 0xc8, 0x37};
    std::vector<int> received;
    size_t sent = 0, retired = 0;
    int boot_inputs = 0, normal_inputs = 0, writes = 0, reads = 0;
    int hold = 0, held_index = -1, retained_cycles = 0, drain = 0;
    bool retained_checked = false;
    m.clk = 0; m.rst = 1; m.host_tv = 0; m.host_ra = 0; m.normal_ack = 0;
    m.host_td = 0;
    for (int i = 0; i < 4; ++i) {
        m.clk = 1; m.eval(); m.clk = 0; m.eval();
    }
    m.rst = 0; m.host_tv = 1; m.host_td = commands[0];
    for (int cycle = 0; cycle < 30000; ++cycle) {
        m.clk = 0; m.eval();
        // Hold each final reply byte for 40 cycles. The next command is
        // already queued, but boot cannot acknowledge it before retirement.
        if (m.host_rv && (received.size() == 3 || received.size() == 7) &&
            held_index != static_cast<int>(received.size())) {
            held_index = static_cast<int>(received.size()); hold = 40;
        }
        m.host_ra = m.host_rv && !hold;
        m.eval();
        if (m.boot_tv) {
            require(retired < expected.size(), "extra boot reply byte after final retirement");
            require(m.boot_td == expected[retired], "boot reply changed before ACK sampling edge");
        }
        if (hold) {
            require(!m.boot_ra, "next command accepted before final peek ACK");
            --hold;
        }
        if (m.boot_tv && m.boot_ta) ++retired;
        if (m.host_rv && m.host_ra) received.push_back(m.host_rd);
        if (m.boot_ra && m.boot_rv) ++boot_inputs;
        if (m.boot_done && m.boot_rv && m.normal_ack) ++normal_inputs;
        if (m.mem_req) {
            if (m.mem_wr) {
                require(writes < 2, "extra count-load memory write");
                require(m.mem_addr == 0x80000070u + writes, "wrong count-load address");
                require(m.mem_be == (1u << writes), "wrong count-load byte enable");
                require(m.mem_data == static_cast<unsigned>(0x41 + writes) << (8 * writes),
                        "wrong count-load data");
                ++writes;
            } else {
                require(reads < 2, "extra peek memory read");
                require(m.mem_addr == 0x80000f00u + 4 * reads, "wrong peek address");
                ++reads;
            }
        }
        if (m.boot_done) {
            require(!m.boot_tv && !m.boot_ra && !m.mem_req, "boot lanes not released at handover");
            require(m.boot_wptr == 0x80000074u, "wrong workspace after final load byte");
            if (m.boot_rv && !m.normal_ack) {
                require(m.boot_rd == 0x99, "final load byte duplicated into normal lane");
                if (++retained_cycles == 40) retained_checked = true;
            }
        }
        const bool ack = m.host_tv && m.host_ta;
        m.clk = 1; m.eval(); m.clk = 0; m.eval();
        if (ack) {
            require(sent < commands.size(), "extra host TX acceptance");
            ++sent;
            m.host_tv = sent < commands.size();
            if (m.host_tv) m.host_td = commands[sent];
        }
        // Switch normal ownership only after proving the trailing byte was
        // held without an ACK; it is consumed once on a later edge.
        if (retained_checked) m.normal_ack = 1;
        if (sent == commands.size() && retired == expected.size()) {
            if (++drain == 2000) {
                require(received == expected, "peek replies lost, reordered or duplicated");
                require(boot_inputs == 13 && normal_inputs == 1, "incorrect boot/normal acceptance counts");
                require(writes == 2 && reads == 2 && retained_checked, "incomplete memory/retention checks");
                std::printf("PASS replies=8 boot_inputs=13 normal_inputs=1 writes=2 reads=2 drain=2000\n");
                return 0;
            }
        }
    }
    std::fprintf(stderr, "bounded retirement/handover timeout: sent=%zu retired=%zu received=%zu\n",
                 sent, retired, received.size());
    return 1;
}
