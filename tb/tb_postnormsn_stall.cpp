// Reuse the public external-memory core fixture. Every request receives an
// independently delayed response; no internal state or register forcing.
#include "Vpostnormsn_stall_dut.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <map>
#include <vector>
#include "cpu_trace.h"
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "failed: %s\n", #x); return 2; } } while (0)
int main(int argc, char **argv) {
    CHECK(argc == 5);
    unsigned delay = std::strtoul(argv[2], nullptr, 0);
    std::ifstream input(argv[1], std::ios::binary);
    std::vector<unsigned char> bytes{std::istreambuf_iterator<char>(input), {}};
    CHECK(!bytes.empty());
    std::map<uint32_t, uint32_t> ram;
    CHECK(bytes.size()==65536);
    for (unsigned i=0; i<bytes.size(); ++i)
        ram[(0x7fff0000u+i)&~3u] |= uint32_t(bytes[i]) << (8*(i&3));
    constexpr uint32_t workspace=0x80000fe0u;
    const uint32_t entry=std::strtoul(argv[3],nullptr,0);
    FILE *trace_file=std::fopen(argv[4],"w"); CHECK(trace_file);
    CpuTrace observer;
    bool body=false, saw_reset=false;
    Vpostnormsn_stall_dut d;
    d.eng_cmd_done_i=0; d.eng_cmd_reply_i=0; d.eng_busy_i=1;
    d.eng_pend1_valid_i=0; d.eng_pend1_hc_i=0; d.eng_pend1_tok_i=0;
    d.cpu_eng_rdata_i=0x80000000; d.mem_ready_i=0; d.mem_rdata_i=0;
    d.rst_i=1; d.clk_i=0; d.eval(); d.clk_i=1; d.eval(); d.rst_i=0;
    bool pending=false, write=false;
    uint32_t address=0, data=0; unsigned be=0, due=0, reads=0, stalls=0;
    bool workspace_done=false;
    for (unsigned cycle=0; cycle<3000; ++cycle) {
        d.clk_i=0; d.mem_ready_i=pending && cycle>=due;
        d.mem_rdata_i=ram[address&~3u]; d.eval();
        if (!pending && d.mem_req_o) {
            pending=true; address=d.mem_addr_o; write=d.mem_wr_o;
            data=d.mem_wdata_o; be=d.mem_wbe_o;
            // The launch edge registers the request. Return a response on
            // a later edge; delay is the number of additional stall cycles.
            due=cycle+delay+1;
            d.mem_ready_i=cycle>=due; d.mem_rdata_i=ram[address&~3u]; d.eval();
            if (body && address==workspace && !write) ++reads;
        }
        if (pending) {
            CHECK(d.mem_req_o && d.mem_addr_o==address && d.mem_wr_o==write);
            if (write) CHECK(d.mem_wdata_o==data && d.mem_wbe_o==be);
            if (body && address==workspace) { CHECK(!write); if (!d.mem_ready_i) ++stalls; }
        }
        bool accepted=pending && d.mem_ready_i;
        if (body && accepted && address==workspace) workspace_done=true;
        if (accepted && write) for (unsigned lane=0; lane<4; ++lane)
            if (be&(1u<<lane)) {
                CHECK(address < 0x7fff0000u || address > 0x7fffffffu);
                unsigned shift=8*lane;
                ram[address&~3u]=(ram[address&~3u]&~(255u<<shift))|(data&(255u<<shift));
            }
        d.clk_i=1; d.eval();
        if (accepted) pending=false;
        if(d.wr_valid_o) observer.write(d.wr_addr_o,d.wr_data_o,d.wr_be_o);
        if(d.trace_valid_o) {
            observer.emit(trace_file,d); CHECK(!std::fflush(trace_file) && !std::ferror(trace_file));
            if(!saw_reset) { CHECK(d.trace_pc_o==0x7ffffffeu); saw_reset=true; }
            if(!body && d.trace_pc_o==entry) {
                CHECK(d.trace_wptr_o==0x80000fe0u && d.trace_a_o==0 && d.trace_b_o==0 && d.trace_c_o==0);
                CHECK(ram[workspace]==0 && reads==0 && !workspace_done);
                body=true; stalls=0;
            }
        }
        if (d.trace_valid_o && d.trace_fn_o==15 && d.trace_op_o==0x6c) {
            CHECK(workspace_done && reads==1 && ram[workspace]==0);
            CHECK(d.trace_a_o==0x80000001u && d.trace_b_o==0 && d.trace_c_o==0);
            CHECK(stalls>=delay && !d.error_o);
            std::printf("reads=%u stalls=%u\n", reads, stalls);
            CHECK(body && saw_reset); std::fclose(trace_file);
            return 0;
        }
        CHECK(!d.eng_cmd_valid_o && !d.error_o);
    }
    CHECK(false);
}
