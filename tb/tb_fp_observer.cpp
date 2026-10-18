// Explicit observer unit driver: authored pin frames, no simulated CPU.
#include "fp_observer.h"
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <map>

struct Frame {
    uint64_t rst_i=0, trace_valid_o=0, trace_pc_o=0, trace_fn_o=0, trace_op_o=0;
    uint64_t trace_a_o=0, trace_b_o=0, trace_c_o=0, trace_wptr_o=0;
    uint64_t fp_trace_valid_o=0, fp_trace_wdesc_o=0, fp_complete_valid_o=0;
    uint64_t fp_complete_pc_o=0, fp_complete_op_o=0;
    uint64_t fp_trace_fa_o=0, fp_trace_fb_o=0, fp_trace_fc_o=0;
    uint64_t fp_trace_double_o=0, fp_trace_round_o=0, fp_trace_error_o=0;
    uint64_t halted_o=0, require_hold=0;
    void set(const std::string &key, uint64_t value) {
#define FIELD(name) if (key == #name) {name=value; return;}
        FIELD(rst_i) FIELD(trace_valid_o) FIELD(trace_pc_o) FIELD(trace_fn_o) FIELD(trace_op_o)
        FIELD(trace_a_o) FIELD(trace_b_o) FIELD(trace_c_o) FIELD(trace_wptr_o)
        FIELD(fp_trace_valid_o) FIELD(fp_trace_wdesc_o) FIELD(fp_complete_valid_o)
        FIELD(fp_complete_pc_o) FIELD(fp_complete_op_o) FIELD(fp_trace_fa_o)
        FIELD(fp_trace_fb_o) FIELD(fp_trace_fc_o) FIELD(fp_trace_double_o)
        FIELD(fp_trace_round_o) FIELD(fp_trace_error_o) FIELD(halted_o) FIELD(require_hold)
#undef FIELD
        throw std::runtime_error("unknown observer frame field: " + key);
    }
};
int main(int argc, char **argv) {
    long cap=100, cycles=20, records=0;
    FILE *cpu=nullptr, *fp=nullptr;
    for (int i=1; i<argc; ++i) {
        if (i+1==argc) return 2;
        std::string option=argv[i], value=argv[++i];
        if (option=="--max-instructions") cap=std::stol(value);
        else if (option=="--max-cycles") cycles=std::stol(value);
        else if (option=="--trace-out") cpu=fopen(value.c_str(),"w");
        else if (option=="--fp-trace-out") fp=fopen(value.c_str(),"w");
        else return 2;
    }
    std::ifstream frames(std::getenv("TB_FP_SCRIPT"));
    if (!frames) return 2;
    FpObserver observer(fp);
    int status=3;
    bool halted=false;
    for (long cycle=0; cycle<cycles; ++cycle) {
        Frame frame; std::string line, word;
        if (std::getline(frames,line)) {
            std::istringstream input(line);
            while (input>>word) {
                auto split=word.find('=');
                frame.set(word.substr(0,split),std::stoull(word.substr(split+1),nullptr,0));
            }
        }
        if (frame.require_hold && !observer.draining()) return 5;
        if (observer.observe(frame,records,cpu!=nullptr)) {
            write_cpu_trace(cpu,frame,"[]"); ++records;
        }
        if (observer.failed()) {status=1; break;}
        halted = halted || frame.halted_o;
        if (observer.stop(halted || records>=cap)) {status=0; break;}
    }
    status=observer.finish(status);
    if (cpu) fclose(cpu);
    if (fp) fclose(fp);
    return status;
}
