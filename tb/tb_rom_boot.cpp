// Boot the CPU from an immutable simulated ROM through its native memif.
// Only the ROM is loaded by the host. CPU state and internal RAM are set by
// executed startup instructions; every startup retirement remains in JSONL.
#include "Vcpu_boot.h"
#include "verilated.h"
#include "cpu_trace.h"
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

static uint64_t number(const char *text) {
    char *end = nullptr;
    errno = 0;
    const auto value = std::strtoull(text, &end, 0);
    if (errno || !*text || *text == '-' || !end || *end)
        throw std::runtime_error("invalid unsigned integer: " + std::string(text));
    return value;
}

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    try {
        std::string image_path, trace_path, memory_path;
        uint64_t steps = 100, max_cycles = 100000;
        uint32_t entry = 0;
        for (int i = 1; i < argc; ++i) {
            const std::string option = argv[i];
            if (i + 1 == argc) throw std::runtime_error("missing value for " + option);
            const char *value = argv[++i];
            if (option == "--rom") image_path = value;
            else if (option == "--trace-out") trace_path = value;
            else if (option == "--mem-out") memory_path = value;
            else if (option == "--test-entry") {
                const auto address = number(value);
                if (address > UINT32_MAX) throw std::runtime_error("test entry exceeds 32 bits");
                entry = uint32_t(address);
            } else if (option == "--steps") steps = number(value);
            else if (option == "--max-cycles") max_cycles = number(value);
            else throw std::runtime_error("unknown option: " + option);
        }
        if (image_path.empty() || trace_path.empty() || !entry || !steps || !max_cycles)
            throw std::runtime_error("--rom, --trace-out, --test-entry and positive limits required");
        std::ifstream input(image_path, std::ios::binary);
        if (!input) throw std::runtime_error("cannot open ROM image");
        std::vector<uint8_t> image((std::istreambuf_iterator<char>(input)), {});
        if (input.bad() || image.size() != 65536)
            throw std::runtime_error("ROM image must contain exactly 65536 bytes");

        Vcpu_boot cpu;
        CpuTrace trace;
        cpu.clk_i = 0;
        cpu.rst_i = 1;
        cpu.tick_i = 0;
        cpu.analyse_i = 0;
        cpu.errorin_i = 0;
        cpu.eventreq_i = 0;
        cpu.rom_load_en_i = 0;
        auto edge = [&]() {
            cpu.clk_i = 1; cpu.eval();
            cpu.clk_i = 0; cpu.eval();
        };
        cpu.eval();
        edge();
        for (unsigned offset = 0; offset < image.size(); offset += 4) {
            uint32_t word = 0;
            for (unsigned lane = 0; lane < 4; ++lane)
                word |= uint32_t(image[offset + lane]) << (8 * lane);
            cpu.rom_load_en_i = 1;
            cpu.rom_load_widx_i = offset / 4;
            cpu.rom_load_data_i = word;
            edge();
            trace.memory[0x7fff0000u + offset] = word;
        }
        cpu.rom_load_en_i = 0;
        edge();
        cpu.rst_i = 0;
        FILE *output = std::fopen(trace_path.c_str(), "w");
        if (!output) throw std::runtime_error("cannot open trace output");
        uint64_t total = 0, body = 0, cycles = 0;
        bool entered = false;
        int result = 3;
        for (; cycles < max_cycles; ++cycles) {
            edge();
            trace.sample_writes(cpu);
            if (cpu.trace_valid_o) {
                if (!entered && cpu.trace_pc_o == entry) entered = true;
                trace.emit(output, cpu);
                ++total;
                if (entered) ++body;
            }
            if (cpu.error_o) { result = 5; break; }
            if (body >= steps || (entered && cpu.halted_o)) { result = 0; break; }
            if (Verilated::gotFinish()) break;
        }
        if (std::fclose(output)) throw std::runtime_error("trace write failed");
        if (!memory_path.empty()) {
            FILE *memory = std::fopen(memory_path.c_str(), "w");
            if (!memory) throw std::runtime_error("cannot open memory output");
            trace.dump(memory);
            if (std::fclose(memory)) throw std::runtime_error("memory write failed");
        }
        cpu.final();
        std::cout << "ROM_BOOT startup_records=" << total - body
                  << " test_records=" << body << " cycles=" << cycles + 1 << '\n';
        if (result) std::cerr << (result == 5 ? "CPU fatal error" : "ROM execution timeout") << '\n';
        return result;
    } catch (const std::exception &error) {
        std::cerr << error.what() << '\n';
        return 2;
    }
}
