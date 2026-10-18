// Boot protocol transactions travel through the actual C012 host registers.
#include "Vc012_parallel_boot.h"
#include "verilated.h"
#include <cstdio>
#include <cstdint>
#include <map>
#include <stdexcept>
#include <vector>

static void require(bool condition, const char *message) {
    if (!condition) throw std::runtime_error(message);
}

struct Host {
    Vc012_parallel_boot m;
    unsigned cycles = 0, commits = 0;
    uint32_t first_pc = 0;
    std::map<uint32_t, uint32_t> writes;
    const char *phase = "reset";
    void tick() {
        m.clk_i = 0; m.eval();
        if (!m.rst_i) {
            if (++cycles >= 200000) {
                std::fprintf(stderr, "phase=%s commits=%u boot=%u writes=%zu\n",
                             phase, commits, unsigned(m.boot_done_o), writes.size());
                throw std::runtime_error("C012 boot host timed out");
            }
            require(!m.error_o, "core signalled error");
            if (m.trace_valid_o) {
                if (!commits) first_pc = m.trace_pc_o;
                ++commits;
            }
            if (m.wr_valid_o && m.wr_be_o == 15)
                writes[m.wr_addr_o] = m.wr_data_o;
        }
        m.clk_i = 1; m.eval(); m.clk_i = 0; m.eval();
    }
    void reset() {
        m.clk_i = 0; m.rst_i = 1; m.cs_n_i = 1;
        m.rs_i = 0; m.rnotw_i = 1; m.d_i = 0; m.load_en_i = 1;
        m.load_data_i = 0x80000000;
        for (unsigned i = 0; i < 2; ++i) {
            m.load_widx_i = 9 + i; tick();
        }
        m.load_en_i = 0; tick(); m.rst_i = 0; tick();
    }
    unsigned read(unsigned rs) {
        m.rs_i = rs; m.rnotw_i = 1; tick();
        m.cs_n_i = 0; tick();
        require(m.d_oe, "C012 register not driven");
        unsigned value = m.d_o;
        tick(); m.cs_n_i = 1; tick(); tick();
        return value;
    }
    void write(unsigned rs, unsigned value) {
        m.rs_i = rs; m.rnotw_i = 0; m.d_i = value;
        tick(); m.cs_n_i = 0; tick(); m.cs_n_i = 1; tick(); tick();
    }
    void send(unsigned byte) {
        while (!(read(3) & 1)) {}
        write(1, byte);
    }
    void word(uint32_t value) {
        for (unsigned i = 0; i < 4; ++i) send((value >> (8 * i)) & 255);
    }
    uint32_t receive_word() {
        uint32_t result = 0;
        for (unsigned i = 0; i < 4; ++i) {
            while (!(read(2) & 1)) {}
            unsigned byte = read(0);
            result |= byte << (8 * i);
        }
        return result;
    }
    void poke(uint32_t addr, uint32_t value) {
        send(0); word(addr); word(value);
    }
    uint32_t peek(uint32_t addr) {
        send(1); word(addr); return receive_word();
    }
};

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    try {
        require(argc == 2, "expected boot program path");
        FILE *file = std::fopen(argv[1], "rb");
        require(file != nullptr, "cannot open program");
        std::vector<unsigned> program;
        for (int b; (b = std::fgetc(file)) != EOF;) program.push_back(b);
        std::fclose(file);
        require(program.size() > 1 && program.size() <= 255, "bad boot image size");
        Host h; h.reset();
        // Repeated zero control/address/data bytes exercise adjacent identical
        // transfers; asymmetric words expose byte ordering and lost replies.
        h.phase = "poke";
        h.poke(0x80000f10, 0x11223344);
        h.poke(0x80000f14, 0x00000000);
        h.phase = "peek";
        require(h.peek(0x80000f10) == 0x11223344, "poke/peek byte ordering mismatch");
        require(h.peek(0x80000f14) == 0, "zero word poke/peek mismatch");
        require(h.peek(0x80000f20) == 0, "untouched word peek mismatch");
        require(!h.m.boot_done_o && h.commits == 0, "peek/poke released CPU");
        h.phase = "count-load";
        h.send(program.size());
        for (unsigned byte : program) h.send(byte);
        h.phase = "program execution";
        while (h.writes[0x80000f00] != 0xdeadbeef ||
               h.writes[0x80000f04] != 0x600dbeef) h.tick();
        require(h.m.boot_done_o, "count-load did not complete boot");
        require(h.first_pc == 0x80000070, "count-load started at wrong address");
        std::printf("PASS boot poke/peek/count-load (%u cycles)\n", h.cycles);
    } catch (const std::exception &e) {
        std::fprintf(stderr, "FAIL: %s\n", e.what()); return 1;
    }
    return 0;
}
