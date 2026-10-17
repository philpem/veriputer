// Independent accepted-decode timing and architectural retirement scoreboard.
// Expected results and costs arrive from the test's independent arithmetic.
#include "Vt425_top.h"
#include "Vt425_top___024root.h"
#include "Vt425_top_t425_top.h"
#include "verilated.h"
#include "batch_args.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>

// Include the complete input record when a case in a batch fails.
static std::string case_context;
#define CHECK(c) do { if (!(c)) { \
    std::fprintf(stderr, "%s\nline %d: %s\n", case_context.c_str(), __LINE__, #c); std::exit(2); \
} } while (0)

static uint64_t number(const char *text) {
    return std::strtoull(text, nullptr, 0);
}

struct Sim {
    Vt425_top d;
    Sim() { d.memory_init_hold_i = 0; }
    std::vector<uint8_t> image;

    void edge() {
        d.clk_i = 1;
        d.eval();
        d.clk_i = 0;
        d.eval();
    }

    void reload() {
        d.rst_i = 1;
        d.tick_i = 0;
        d.load_en_i = 0;
        d.boot_en_i = 0;
        d.boot_iptr_i = 0x80000070;
        d.eval();
        edge();
        CHECK(!d.trace_valid_o && !d.wr_valid_o && !d.e_we_o);
        for (unsigned i = 0; i < image.size(); i += 4) {
            d.load_en_i = 1;
            d.load_widx_i = (0x80000070 + i) / 4;
            d.load_data_i = uint32_t(image[i]) | (uint32_t(image[i+1]) << 8) |
                (uint32_t(image[i+2]) << 16) | (uint32_t(image[i+3]) << 24);
            edge();
            CHECK(!d.trace_valid_o && !d.wr_valid_o && !d.e_we_o);
        }
        d.load_en_i = 0;
        d.rst_i = 0;
        d.eval();
    }

    void load(const char *path) {
        FILE *file = std::fopen(path, "rb");
        CHECK(file);
        int byte;
        while ((byte = std::fgetc(file)) != EOF) image.push_back(byte);
        CHECK(!std::ferror(file));
        std::fclose(file);
        image.resize((image.size()+3) & ~size_t(3), 0);
        reload();
    }
};

static int run_case(int argc, char **argv) {
    CHECK(argc >= 14 && argc <= 16);
    bool reset_pending = argc >= 15 &&
        (std::strcmp(argv[14], "reset") == 0 || std::strncmp(argv[14], "reset:", 6) == 0);
    // Optional reset:N cancels after the Nth accepted execution edge. The
    // original reset form still cancels immediately before retirement.
    const unsigned reset_phase = reset_pending && argv[14][5] == ':' ?
        unsigned(number(argv[14]+6)) : unsigned(number(argv[13])-1);
    const bool halt_mode = argc == 16;
    const uint32_t fn = number(argv[2]), op = number(argv[3]), pc = number(argv[4]);
    const uint32_t a = number(argv[5]), b = number(argv[6]), c = number(argv[7]);
    const uint32_t answer_a = number(argv[8]), answer_b = number(argv[9]);
    const uint32_t answer_c = number(argv[10]);
    const bool old_error = number(argv[11]), new_error = number(argv[12]);
    const unsigned latency = number(argv[13]);
    Sim sim;
    sim.load(argv[1]);
    auto &d = sim.d;
    bool accepted = false, committed = false;
    uint64_t begin = 0, ticks = 0;

    for (uint64_t cycle = 0; cycle < 5000; ++cycle) {
        d.tick_i = cycle % 20 == 0;
        d.eval();
        auto *r = d.rootp->t425_top;
        // Identify final decode by exact byte PC. Trace PC is the FIRST
        // prefix byte, so the retirement check below uses the saved opcode.
        const bool decode = r->core__DOT__body_en && r->core__DOT__state == 1 &&
            !r->core__DOT__decode_unit_blocked && r->core__DOT__pc_now == pc &&
            r->core__DOT__dfn == fn && r->core__DOT__op_now == op;
        if (decode) {
            CHECK(!accepted);
            accepted = true;
            begin = cycle;
            CHECK(r->core__DOT__areg == a && r->core__DOT__breg == b &&
                  r->core__DOT__creg == c);
            CHECK(bool(r->core__DOT__status_reg >> 31) == old_error);
        }
        if (d.tick_i) ++ticks;
        sim.edge();
        CHECK(r->core__DOT__clk0_r == ticks);
        if (accepted && d.trace_valid_o && d.trace_fn_o == fn && d.trace_op_o == op) {
            CHECK(!committed);
            committed = true;
            if (cycle-begin+1 != latency) {
                std::fprintf(stderr, "%s\nlatency got %llu expected %u fn%x op%x\n",
                    case_context.c_str(),
                    static_cast<unsigned long long>(cycle-begin+1), latency, fn, op);
                return 2;
            }
            CHECK(d.trace_a_o == answer_a && d.trace_b_o == answer_b &&
                  d.trace_c_o == answer_c);
            CHECK(r->core__DOT__areg == answer_a && r->core__DOT__breg == answer_b &&
                  r->core__DOT__creg == answer_c);
            CHECK(bool(r->core__DOT__status_reg >> 31) == new_error);
            CHECK(bool(r->core__DOT__error_halt_r) ==
                  (halt_mode && new_error && !old_error));
            CHECK(!d.wr_valid_o && !d.e_we_o);
        }
        if (accepted && !committed) {
            CHECK(r->core__DOT__areg == a && r->core__DOT__breg == b &&
                  r->core__DOT__creg == c);
            CHECK(bool(r->core__DOT__status_reg >> 31) == old_error);
            CHECK(!d.trace_valid_o && !d.wr_valid_o && !d.e_we_o);
            // Cancel a live result and rerun after loading fresh RAM. A reset
            // cancels both the arithmetic unit and any deferred commit packet.
            if (reset_pending && cycle-begin+1 == reset_phase) {
                reset_pending = false;
                sim.reload();
                accepted = committed = false;
                ticks = 0;
                cycle = uint64_t(-1);
            }
        }
        CHECK(!d.error_o);
        if (d.halted_o) {
            CHECK(committed);
            return 0;
        }
    }
    CHECK(false);
}

// One quoted argument vector per logical record (quoted newlines allowed).
// Each run_case owns a fresh DUT and performs the same reset/load sequence
// as the original standalone invocation.
int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    if (argc != 2 || std::string(argv[1]) != "--batch")
        return run_case(argc, argv);
    std::string line;
    unsigned count = 0;
    while (read_batch_record(std::cin, line)) {
        case_context = "batch case " + std::to_string(count + 1) + ": " + line;
        std::istringstream input(line);
        std::vector<std::string> args{argv[0]};
        input >> std::ws;
        while (input.peek() != std::char_traits<char>::eof()) {
            std::string arg;
            CHECK(bool(input >> std::quoted(arg)));
            args.push_back(arg);
            input >> std::ws;
        }
        CHECK(args.size() > 1);
        std::vector<char *> pointers;
        for (auto &arg : args) pointers.push_back(&arg[0]);
        const int result = run_case(int(pointers.size()), pointers.data());
        if (result) return result;
        ++count;
    }
    CHECK(!std::cin.bad());
    CHECK(count > 0);
    std::printf("batch-ok %u\n", count);
    return 0;
}
