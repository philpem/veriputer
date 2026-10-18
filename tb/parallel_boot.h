// Real parallel-link boot support for accepted-decode CPU scoreboards.
// Transport helpers never own the clock. The caller supplies a clock callback
// which accounts for every externally supplied timer tick, including startup.
#pragma once
#include "cpu_trace.h"
#include <algorithm>
#include <cerrno>
#include <cstdlib>
#include <filesystem>
#include <iomanip>
#include <memory>
#include <cstdint>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

class ParallelBoot {
    unsigned boot_lane = 0;
    std::vector<uint8_t> stream;
    size_t sent = 0;
    size_t primary_size = 0, loader_size = 0;
    std::string image_path;
    std::unique_ptr<FILE, int (*)(FILE *)> trace_file{nullptr, &std::fclose};

    void new_trace_epoch() {
        trace_file.reset();
        namespace fs = std::filesystem;
        // One atomically allocated directory per host process. A shared
        // counter avoids rescanning prior cases when each Sim is short lived.
        static const fs::path run_directory = []() {
            const char *override_dir = std::getenv("CPU_BOOT_ARTIFACT_DIR");
            const fs::path base = override_dir ? fs::path(override_dir) :
                fs::current_path() / "sim/build/cpu-boot-traces";
            fs::create_directories(base);
            const auto pattern = (base / "run-XXXXXX").string();
            std::vector<char> writable(pattern.begin(), pattern.end());
            writable.push_back('\0');
            const char *created = ::mkdtemp(writable.data());
            if (!created) throw std::runtime_error("cannot create boot artifact run directory");
            return fs::path(created);
        }();
        static uint64_t epoch = 0;
        const auto directory = run_directory / ("epoch-" + std::to_string(epoch++));
        if (!fs::create_directory(directory))
            throw std::runtime_error("boot artifact epoch already exists: " + directory.string());
        fs::copy_file(image_path, directory / "payload.bin");
        fs::copy_file(image_path + ".boot", directory / "boot.btl");
        std::ofstream metadata(directory / "source.txt");
        metadata << "source=" << std::quoted(image_path) << '\n';
        std::error_code error;
        const auto executable = fs::read_symlink("/proc/self/exe", error);
        metadata << "executable=" << std::quoted(error ? "unknown" : executable.string()) << '\n';
        metadata.close();
        if (!metadata) throw std::runtime_error("cannot write boot artifact metadata");
        const auto path = directory / "trace.jsonl";
        FILE *file = std::fopen(path.string().c_str(), "w");
        if (!file) throw std::runtime_error("cannot create boot trace: " + path.string());
        trace_file.reset(file);
        std::fprintf(stderr, "CPU boot artifacts: %s\n", directory.string().c_str());
    }

    static void require(bool ok, const char *message) {
        if (!ok) throw std::runtime_error(message);
    }
    static std::vector<uint8_t> read(const std::string &path) {
        std::ifstream file(path, std::ios::binary);
        require(bool(file), "cannot open parallel boot image/sidecar");
        std::vector<uint8_t> bytes((std::istreambuf_iterator<char>(file)), {});
        require(!file.bad(), "cannot read parallel boot image/sidecar");
        return bytes;
    }

public:
    explicit ParallelBoot(unsigned lane = 0) : boot_lane(lane) {
        require(lane < 4, "boot lane must be 0..3");
    }

    // Durable JSONL retains startup and payload retirements. Mirror state
    // survives CPU reset just as the hardware RAM does.
    CpuTrace observer;
    uint64_t startup_records = 0;

    void load(const char *path) {
        image_path = path;
        const auto payload = read(path);
        stream = read(std::string(path) + ".boot");
        require(!payload.empty() && payload.size() <= 3728, "invalid boot payload size");
        require(!stream.empty() && stream[0] >= 2, "invalid primary count-load");
        primary_size = stream[0];
        require(stream.size() > 1 + primary_size + payload.size(), "truncated boot sidecar");
        loader_size = stream.size() - 1 - primary_size - payload.size();
        require(loader_size <= 192, "second stage overlaps saved context");
        require(std::equal(payload.begin(), payload.end(), stream.end() - payload.size()),
                "boot sidecar does not match raw payload");
    }

    template<class Model> void reset_inputs(Model &d) {
        new_trace_epoch();
        sent = 0;
        startup_records = 0;
        observer.writes.clear();
        d.memory_init_hold_i = 0;
        d.tick_i = 0;
        d.load_en_i = 0;
        d.load_widx_i = 0;
        d.load_data_i = 0;
        d.boot_en_i = 1;
        d.bootfromrom_i = 0;
        d.boot_iptr_i = 0;
        d.analyse_i = d.errorin_i = d.eventreq_i = 0;
        d.ext_mem_ready_i = 0;
        d.ext_mem_rdata_i = 0;
        d.link0_in_valid_i = d.link1_in_valid_i = 0;
        d.link2_in_valid_i = d.link3_in_valid_i = 0;
        d.link0_in_d_i = d.link1_in_d_i = 0;
        d.link2_in_d_i = d.link3_in_d_i = 0;
        d.link0_out_ack_i = d.link1_out_ack_i = 0;
        d.link2_out_ack_i = d.link3_out_ack_i = 0;
    }

    template<class Model> void drive(Model &d) const {
        const bool valid = sent < stream.size();
        const uint8_t data = valid ? stream[sent] : 0;
        switch (boot_lane) {
        case 0: d.link0_in_valid_i = valid; d.link0_in_d_i = data; break;
        case 1: d.link1_in_valid_i = valid; d.link1_in_d_i = data; break;
        case 2: d.link2_in_valid_i = valid; d.link2_in_d_i = data; break;
        case 3: d.link3_in_valid_i = valid; d.link3_in_d_i = data; break;
        }
    }
    template<class Model> bool accepted(const Model &d) const {
        if (sent == stream.size()) return false;
        switch (boot_lane) {
        case 0: return d.link0_in_ack_o;
        case 1: return d.link1_in_ack_o;
        case 2: return d.link2_in_ack_o;
        default: return d.link3_in_ack_o;
        }
    }
    void complete_edge(bool ack) { if (ack) ++sent; }

    // Called after every rising edge, during bootstrap AND the payload.
    template<class Model> void observe(const Model &d) {
        observer.sample_writes(d);
        if (d.trace_valid_o) {
            require(bool(trace_file), "missing trace epoch");
            observer.emit(trace_file.get(), d);
            require(std::fflush(trace_file.get()) == 0 && !std::ferror(trace_file.get()),
                    "boot trace write failed");
        }
    }

    template<class Model, class Clock> void run(Model &d, Clock clock, uint32_t expected_workspace = 0x80001000u,
             uint32_t expected_high_head = 0x80000000u,
             uint32_t setup_pc_begin = 0, uint32_t setup_pc_end = 0) {
        require(!stream.empty(), "boot stream has not been loaded");
        for (unsigned guard = 0; guard < 100000; ++guard) {
            drive(d);
            d.eval();
            const bool ack = accepted(d);
            clock();
            complete_edge(ack);
            require(!d.error_o, "CPU error during bootstrap");
            if (d.trace_valid_o) {
                ++startup_records;
                if (startup_records == 1)
                    require(d.trace_pc_o == 0x80000070u, "wrong primary entry");
                const bool primary_pc = d.trace_pc_o >= 0x80000070u &&
                    d.trace_pc_o < 0x80000070u + primary_size;
                const bool loader_pc = d.trace_pc_o >= 0x80000f00u &&
                    d.trace_pc_o < 0x80000f00u + loader_size;
                const bool setup_pc = d.trace_pc_o >= setup_pc_begin &&
                    d.trace_pc_o < setup_pc_end;
                require(primary_pc || loader_pc || setup_pc, "unexpected bootstrap retirement");
                if (loader_pc && d.trace_fn_o == 0) {
                    require(uint32_t(0x80000f00u + loader_size + d.trace_op_o) ==
                        0x80000070u, "loader jump does not target payload");
                    require(sent == stream.size(), "bootstrap left stream bytes unread");
                    require(d.trace_a_o == 0 && d.trace_b_o == 0 && d.trace_c_o == 0 &&
                        d.trace_wptr_o == expected_workspace, "incorrect payload entry state");
                    require(observer.memory[0x80000024u] == expected_high_head &&
                        observer.memory[0x80000028u] == 0x80000000u,
                        "startup did not initialise timer queues");
                    drive(d); // The consumed stream deasserts its selected lane.
                    d.eval();
                    return;
                }
            }
        }
        throw std::runtime_error("parallel boot timeout");
    }
};
