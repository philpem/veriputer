// Simulation-only two-CPU ROM boot and direct parallel network observer.
#include "Vfour_link_pair.h"
#include "verilated.h"
#include "cpu_trace.h"
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <vector>

struct Snapshot {
    uint32_t trace_valid_o;
    uint32_t trace_pc_o;
    uint32_t trace_fn_o;
    uint32_t trace_op_o;
    uint32_t trace_a_o;
    uint32_t trace_b_o;
    uint32_t trace_c_o;
    uint32_t trace_wptr_o;
    uint32_t wr_valid_o;
    uint32_t wr_copy_word_o;
    uint32_t wr_addr_o;
    uint32_t wr_data_o;
    uint32_t wr_be_o;
    uint32_t e_we_o;
    uint32_t e_waddr_o;
    uint32_t e_wbe_o;
    uint32_t e_wdata_o;
    uint32_t error_o;
    uint32_t halted_o;
    Snapshot(const Vfour_link_pair &m, bool core) {
        trace_valid_o = core ? m.trace_valid1_o : m.trace_valid0_o;
        trace_pc_o = core ? m.trace_pc1_o : m.trace_pc0_o;
        trace_fn_o = core ? m.trace_fn1_o : m.trace_fn0_o;
        trace_op_o = core ? m.trace_op1_o : m.trace_op0_o;
        trace_a_o = core ? m.trace_a1_o : m.trace_a0_o;
        trace_b_o = core ? m.trace_b1_o : m.trace_b0_o;
        trace_c_o = core ? m.trace_c1_o : m.trace_c0_o;
        trace_wptr_o = core ? m.trace_wptr1_o : m.trace_wptr0_o;
        wr_valid_o = core ? m.wr_valid1_o : m.wr_valid0_o;
        wr_copy_word_o = core ? m.wr_copy_word1_o : m.wr_copy_word0_o;
        wr_addr_o = core ? m.wr_addr1_o : m.wr_addr0_o;
        wr_data_o = core ? m.wr_data1_o : m.wr_data0_o;
        wr_be_o = core ? m.wr_be1_o : m.wr_be0_o;
        e_we_o = core ? m.e_we1_o : m.e_we0_o;
        e_waddr_o = core ? m.e_waddr1_o : m.e_waddr0_o;
        e_wbe_o = core ? m.e_wbe1_o : m.e_wbe0_o;
        e_wdata_o = core ? m.e_wdata1_o : m.e_wdata0_o;
        error_o = core ? m.error1_o : m.error0_o;
        halted_o = core ? m.halted1_o : m.halted0_o;
    }
};

static std::vector<uint8_t> image(const std::string &path) {
    std::ifstream file(path, std::ios::binary);
    if (!file) throw std::runtime_error("cannot open ROM " + path);
    std::vector<uint8_t> bytes((std::istreambuf_iterator<char>(file)), {});
    if (file.bad() || bytes.size() != 65536)
        throw std::runtime_error("each ROM must contain exactly 65536 bytes");
    return bytes;
}
static uint32_t word(const std::vector<uint8_t> &bytes, unsigned index) {
    uint32_t result = 0;
    for (unsigned lane=0; lane<4; ++lane) result |= uint32_t(bytes[4*index+lane]) << (8*lane);
    return result;
}
static FILE *output(const std::string &path) {
    FILE *file = fopen(path.c_str(), "w");
    if (!file) throw std::runtime_error("cannot open output " + path);
    return file;
}
int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    try {
        std::string rom[2], directory;
        unsigned long long limit=300000;
        for (int i=1; i<argc; ++i) {
            std::string option=argv[i];
            if (++i==argc) throw std::runtime_error("missing option value");
            if (option=="--rom0") rom[0]=argv[i];
            else if (option=="--rom1") rom[1]=argv[i];
            else if (option=="--workdir") directory=argv[i];
            else if (option=="--max-cycles") {
                errno=0; char *end=nullptr; limit=strtoull(argv[i], &end, 0);
                if (errno || !*argv[i] || *argv[i]=='-' || *end || !limit)
                    throw std::runtime_error("invalid cycle limit");
            } else throw std::runtime_error("unknown option " + option);
        }
        if (directory.empty() || rom[0].empty() || rom[1].empty())
            throw std::runtime_error("require two ROMs and workdir");
        const auto image0=image(rom[0]), image1=image(rom[1]);
        Vfour_link_pair m;
        CpuTrace trace[2];
        FILE *files[2]={output(directory+"/rtl0.jsonl"),output(directory+"/rtl1.jsonl")};
        FILE *links=output(directory+"/links.jsonl");
        m.clk_i=0; m.rst_i=1; m.rom_load_en_i=0; m.eval();
        for (unsigned index=0; index<16384; ++index) {
            m.rom_load_en_i=1; m.rom_load_widx_i=index;
            m.rom0_load_data_i=word(image0,index); m.rom1_load_data_i=word(image1,index);
            m.clk_i=1; m.eval(); m.clk_i=0; m.eval();
            if (m.trace_valid0_o || m.trace_valid1_o || m.wr_valid0_o || m.wr_valid1_o)
                throw std::runtime_error("reset emitted CPU observation");
        }
        m.rom_load_en_i=0; m.rst_i=0;
        int result=3;
        for (unsigned long long cycle=0; cycle<limit; ++cycle) {
            m.eval();
            const unsigned taken[2]={m.transfer0_o,m.transfer1_o};
            const uint32_t data[2]={m.data0_o,m.data1_o};
            m.clk_i=1; m.eval();
            for (unsigned core=0; core<2; ++core) {
                Snapshot sample(m,core);
                trace[core].sample_writes(sample);
                if (sample.trace_valid_o) {
                    trace[core].emit(files[core],sample);
                    if (fflush(files[core]) || ferror(files[core]))
                        throw std::runtime_error("CPU trace write failed");
                }
                for (unsigned lane=0; lane<4; ++lane) if (taken[core]&(1u<<lane))
                    fprintf(links,"{\"cycle\":%llu,\"core\":%u,\"lane\":%u,\"data\":%u}\n",
                            cycle,core,lane,(data[core]>>(8*lane))&255);
            }
            if (fflush(links) || ferror(links)) throw std::runtime_error("link trace write failed");
            m.clk_i=0; m.eval();
            if (m.error0_o || m.error1_o) { result=5; break; }
            if (m.halted0_o && m.halted1_o) { result=0; break; }
        }
        for (unsigned core=0; core<2; ++core) {
            fclose(files[core]);
            FILE *memory=output(directory+"/mem"+std::to_string(core)+".json");
            trace[core].dump(memory); fclose(memory);
        }
        fclose(links);
        if (result) fprintf(stderr,"four-link pair did not halt cleanly: %d\n",result);
        return result;
    } catch (const std::exception &error) {
        fprintf(stderr,"four-link harness: %s\n",error.what()); return 2;
    }
}
