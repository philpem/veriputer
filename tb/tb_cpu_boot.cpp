// Boot through the normal ROM/native-memory or parallel-link interface.
// CPU state is established by startup instructions; every retirement stays
// in JSONL. The driver never writes CPU registers or internal RAM directly.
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

static void input_lane(Vcpu_boot &cpu, unsigned link, uint8_t data, bool valid) {
    switch (link) {
    case 0: cpu.link0_in_d_i = data; cpu.link0_in_valid_i = valid; break;
    case 1: cpu.link1_in_d_i = data; cpu.link1_in_valid_i = valid; break;
    case 2: cpu.link2_in_d_i = data; cpu.link2_in_valid_i = valid; break;
    case 3: cpu.link3_in_d_i = data; cpu.link3_in_valid_i = valid; break;
    }
}

static bool input_ack(const Vcpu_boot &cpu, unsigned link) {
    switch (link) {
    case 0: return cpu.link0_in_ack_o;
    case 1: return cpu.link1_in_ack_o;
    case 2: return cpu.link2_in_ack_o;
    default: return cpu.link3_in_ack_o;
    }
}

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    try {
        std::string image_path, stream_path, trace_path, memory_path;
        uint64_t steps = 100, max_cycles = 100000, entry_visits = 1;
        uint64_t link = 0, byte_delay = 0;
        uint32_t entry = 0;
        for (int i = 1; i < argc; ++i) {
            const std::string option = argv[i];
            if (i + 1 == argc) throw std::runtime_error("missing value for " + option);
            const char *value = argv[++i];
            if (option == "--rom") image_path = value;
            else if (option == "--link-stream") stream_path = value;
            else if (option == "--trace-out") trace_path = value;
            else if (option == "--mem-out") memory_path = value;
            else if (option == "--test-entry") {
                const auto address = number(value);
                if (address > UINT32_MAX) throw std::runtime_error("test entry exceeds 32 bits");
                entry = uint32_t(address);
            } else if (option == "--steps") steps = number(value);
            else if (option == "--max-cycles") max_cycles = number(value);
            else if (option == "--entry-visits") entry_visits = number(value);
            else if (option == "--link") link = number(value);
            else if (option == "--byte-delay") byte_delay = number(value);
            else throw std::runtime_error("unknown option: " + option);
        }
        const bool link_boot = !stream_path.empty();
        if (image_path.empty() == stream_path.empty() || trace_path.empty() ||
            !entry || !steps || !max_cycles || !entry_visits || link > 3)
            throw std::runtime_error("select --rom or --link-stream; trace/test entry, positive limits and link 0..3 required");
        std::ifstream input(link_boot ? stream_path : image_path, std::ios::binary);
        if (!input) throw std::runtime_error("cannot open boot image");
        std::vector<uint8_t> image((std::istreambuf_iterator<char>(input)), {});
        if (input.bad()) throw std::runtime_error("boot image read failed");
        if (!link_boot && image.size() != 65536)
            throw std::runtime_error("ROM image must contain exactly 65536 bytes");
        if (link_boot && (image.empty() || image[0] < 2 || image.size() < 1u + image[0]))
            throw std::runtime_error("link stream requires a complete primary count-load");

        Vcpu_boot cpu;
        CpuTrace trace;
        cpu.clk_i = 0;
        cpu.rst_i = 1;
        cpu.tick_i = 0;
        cpu.analyse_i = 0;
        cpu.errorin_i = 0;
        cpu.eventreq_i = 0;
        cpu.rom_load_en_i = 0;
        for (unsigned lane = 0; lane < 4; ++lane) input_lane(cpu, lane, 0, false);
        cpu.link0_out_ack_i = cpu.link1_out_ack_i = 0;
        cpu.link2_out_ack_i = cpu.link3_out_ack_i = 0;
        auto edge = [&]() {
            cpu.clk_i = 1; cpu.eval();
            cpu.clk_i = 0; cpu.eval();
        };
        cpu.eval();
        edge();
        for (unsigned offset = 0; !link_boot && offset < image.size(); offset += 4) {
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
        uint64_t total = 0, body = 0, cycles = 0, visits = 0, delay_left = 0;
        uint64_t first_body_cycle = 0, last_body_cycle = 0;
        size_t sent = 0;
        bool entered = false;
        int result = 3;
        for (; cycles < max_cycles; ++cycles) {
            const bool offer = link_boot && sent < image.size() && !delay_left;
            if (link_boot) input_lane(cpu, unsigned(link), offer ? image[sent] : 0, offer);
            cpu.eval();
            // ACK is combinational and belongs to the byte present before
            // this edge. Sample it before clocking, then advance the stream.
            const bool accepted = offer && input_ack(cpu, unsigned(link));
            edge();
            if (accepted) { ++sent; delay_left = byte_delay; }
            else if (delay_left) --delay_left;
            trace.sample_writes(cpu);
            if (cpu.trace_valid_o) {
                if (!entered && cpu.trace_pc_o == entry && ++visits == entry_visits)
                    entered = true;
                trace.emit(output, cpu);
                ++total;
                if (entered) {
                    if (!body) first_body_cycle = cycles;
                    last_body_cycle = cycles;
                    ++body;
                }
            }
            if (cpu.error_o) { result = 5; break; }
            if (body >= steps || (entered && cpu.halted_o)) {
                if (!link_boot || sent == image.size()) result = 0;
                break;
            }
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
        std::cout << (link_boot ? "LINK_BOOT" : "ROM_BOOT")
                  << " startup_records=" << total - body
                  << " test_records=" << body
                  << " test_cycles=" << (body ? last_body_cycle - first_body_cycle + 1 : 0)
                  << " cycles=" << (cycles < max_cycles ? cycles + 1 : cycles);
        if (link_boot) std::cout << " sent_bytes=" << sent;
        std::cout << '\n';
        if (result) std::cerr << (result == 5 ? "CPU fatal error" :
            link_boot ? "Link execution timeout or unconsumed stream" : "ROM execution timeout") << '\n';
        return result;
    } catch (const std::exception &error) {
        std::cerr << error.what() << '\n';
        return 2;
    }
}
