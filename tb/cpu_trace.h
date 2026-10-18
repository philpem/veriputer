// Shared integer retirement observer for booted CPU harnesses.
// Physical MOVE word writes expand to the logical byte writes in JSONL.
#pragma once
#include <cstdint>
#include <cstdio>
#include <map>
#include <tuple>
#include <vector>

struct CpuTrace {
    std::map<uint32_t, uint32_t> memory;
    std::vector<std::tuple<uint32_t, uint32_t, uint32_t>> writes;

    void write(uint32_t address, uint32_t data, unsigned lanes,
               bool logical = true, bool copy_word = false) {
        const uint32_t base = address & ~3u;
        if (lanes == 15 && !copy_word) {
            const auto old = memory[base];
            memory[base] = data;
            if (logical) writes.emplace_back(address, old, data);
            return;
        }
        for (unsigned lane = 0; lane < 4; ++lane) {
            if (!(lanes & (1u << lane))) continue;
            const unsigned shift = 8 * lane;
            const auto old = (memory[base] >> shift) & 255;
            const auto value = (data >> shift) & 255;
            memory[base] = (memory[base] & ~(255u << shift)) | (value << shift);
            if (logical) writes.emplace_back(base + lane, old, value);
        }
    }

    template<class Model> void sample_writes(const Model &cpu) {
        if (cpu.e_we_o)
            write(cpu.e_waddr_o, cpu.e_wdata_o, cpu.e_wbe_o, false);
        if (cpu.wr_valid_o)
            write(cpu.wr_addr_o, cpu.wr_data_o, cpu.wr_be_o, true,
                  cpu.wr_copy_word_o);
    }

    template<class Model> void emit(FILE *file, const Model &cpu) {
        std::fprintf(file,
            "{\"pc\":%u,\"fn\":%u,\"op\":%u,\"A\":%u,\"B\":%u,\"C\":%u,"
            "\"Wptr\":%u,\"writes\":[",
            cpu.trace_pc_o, unsigned(cpu.trace_fn_o), cpu.trace_op_o,
            cpu.trace_a_o, cpu.trace_b_o, cpu.trace_c_o, cpu.trace_wptr_o);
        bool first = true;
        for (const auto &[address, old, value] : writes) {
            std::fprintf(file, "%s[%u,%u,%u]", first ? "" : ",", address, old, value);
            first = false;
        }
        std::fputs("]}\n", file);
        writes.clear();
    }

    void dump(FILE *file) const {
        std::fputs("{", file);
        bool first = true;
        for (const auto &[address, value] : memory) {
            std::fprintf(file, "%s\"%08x\":%u", first ? "" : ",", address, value);
            first = false;
        }
        std::fputs("}\n", file);
    }
};
