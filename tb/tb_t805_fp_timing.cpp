// Read-only timing probes; operands and code enter through real link bootstrap.
#include "Vt425_top.h"
#include "Vt425_top___024root.h"
#include "Vt425_top_t425_top.h"
#include "verilated.h"
#include "parallel_boot.h"
#include <cstdio>
#include <stdexcept>

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    if (argc != 2) throw std::runtime_error("expected payload with .boot sidecar");
    Vt425_top d;
    ParallelBoot boot;
    boot.load(argv[1]);
    boot.reset_inputs(d);
    auto edge = [&]() {
        d.clk_i = 1; d.eval();
        d.clk_i = 0; d.eval();
        if (!d.rst_i) boot.observe(d);
    };
    d.rst_i = 1; edge(); d.rst_i = 0; d.eval();
    boot.run(d, edge);
    uint32_t last_attempt = 0;
    for (unsigned cycle = 0; cycle < 30000; ++cycle) {
        d.eval();
        auto *r = d.rootp->t425_top;
        const bool final_decode = r->core__DOT__body_en &&
            r->core__DOT__state == 1 && r->core__DOT__dfn == 15;
        if (final_decode && last_attempt != r->core__DOT__pc_now) {
            last_attempt = r->core__DOT__pc_now;
            std::printf("{\"event\":\"decode\",\"cycle\":%u,\"pc\":%u,\"final_pc\":%u,\"op\":%u,\"selector\":%u}\n",
                cycle, r->core__DOT__insn_pc, r->core__DOT__pc_now,
                r->core__DOT__op_now, r->core__DOT__areg);
        }
        if (final_decode && r->core__DOT__dec_op_ok)
            std::printf("{\"event\":\"accept\",\"cycle\":%u,\"pc\":%u}\n",
                cycle, r->core__DOT__insn_pc);
        if (r->core__DOT__fp_dispatch)
            std::printf("{\"event\":\"dispatch\",\"cycle\":%u,\"pc\":%u}\n",
                cycle, r->core__DOT__insn_pc);
        edge();
        if (d.trace_valid_o)
            std::printf("{\"event\":\"retire\",\"cycle\":%u,\"pc\":%u,\"fn\":%u,\"op\":%u,\"a\":%u,\"fa\":%llu,\"tags\":%u,\"error\":%u}\n",
                cycle, d.trace_pc_o, d.trace_fn_o, d.trace_op_o, d.trace_a_o,
                static_cast<unsigned long long>(d.fp_trace_fa_o),
                d.fp_trace_double_o, d.fp_trace_error_o);
        if (d.fp_complete_valid_o)
            std::printf("{\"event\":\"complete\",\"cycle\":%u,\"pc\":%u,\"op\":%u,\"fa\":%llu,\"tags\":%u,\"error\":%u}\n",
                cycle, d.fp_complete_pc_o, d.fp_complete_op_o,
                static_cast<unsigned long long>(d.fp_trace_fa_o),
                d.fp_trace_double_o, d.fp_trace_error_o);
        if (d.error_o) throw std::runtime_error("unexpected CPU error");
        if (d.halted_o) {
            if (r->core__DOT__fp_job_pending_r)
                throw std::runtime_error("halted with incomplete FP work");
            return 0;
        }
    }
    throw std::runtime_error("FP timing fixture timeout");
}
