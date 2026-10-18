// Shared pin-only FP retirement observer. This contains no CPU execution or
// bootstrap model; protocol units and real CPU harnesses use the same ordering.
#ifndef TB_FP_OBSERVER_H
#define TB_FP_OBSERVER_H
#include <cstdio>
#include <cstdint>
#include <deque>

class FpObserver {
    struct Issue { long commit; uint32_t pc, op, owner; };
    FILE *output_;
    std::deque<Issue> pending_;
    bool draining_ = false;
    bool failed_ = false;
    void fail(const char *message) {
        fprintf(stderr, "%s\n", message); failed_ = true;
    }
public:
    explicit FpObserver(FILE *output) : output_(output) {}
    bool draining() const { return draining_; }
    bool failed() const { return failed_; }
    bool pending() const { return !pending_.empty(); }

    // commit is the global CPU retirement index, including bootstrap. Enqueue
    // before completion, and cancel after completion, including on START.
    template<class Pins> bool observe(const Pins &p, long commit, bool cpu_output) {
        if (output_ && p.fp_trace_valid_o && !p.trace_valid_o)
            fail("FP issue without CPU commit");
        if (draining_ && p.trace_valid_o && (cpu_output || output_))
            fail("CPU commit while draining FP completion");
        const bool accepted = p.trace_valid_o && !draining_;
        if (accepted && output_ && p.fp_trace_valid_o)
            pending_.push_back({commit, uint32_t(p.trace_pc_o),
                                uint32_t(p.trace_op_o), uint32_t(p.fp_trace_wdesc_o)});
        if (output_ && p.fp_complete_valid_o) {
            if (pending_.empty()) fail("FP completion without pending issue");
            else {
                const Issue issue = pending_.front();
                if (issue.pc != p.fp_complete_pc_o || issue.op != p.fp_complete_op_o ||
                    issue.owner != p.fp_trace_wdesc_o) {
                    fprintf(stderr, "FP completion metadata does not match oldest issue: "
                            "expected pc=%08x op=%x owner=%08x; got pc=%08x op=%x owner=%08x\n",
                            issue.pc, issue.op, issue.owner, uint32_t(p.fp_complete_pc_o),
                            uint32_t(p.fp_complete_op_o), uint32_t(p.fp_trace_wdesc_o));
                    failed_ = true;
                } else {
                    static const char *round_names[] = {"nearest", "zero", "positive", "negative"};
                    fprintf(output_,
                        "{\"version\":1,\"commit\":%ld,\"pc\":%u,\"op\":%u,\"wdesc\":%u,"
                        "\"stack\":[{\"bits\":%llu,\"precision\":%u},{\"bits\":%llu,\"precision\":%u},"
                        "{\"bits\":%llu,\"precision\":%u}],\"rounding\":\"%s\",\"error\":%s}\n",
                        issue.commit, issue.pc, issue.op, issue.owner,
                        (unsigned long long)p.fp_trace_fa_o, (p.fp_trace_double_o & 1) ? 64u : 32u,
                        (unsigned long long)p.fp_trace_fb_o, (p.fp_trace_double_o & 2) ? 64u : 32u,
                        (unsigned long long)p.fp_trace_fc_o, (p.fp_trace_double_o & 4) ? 64u : 32u,
                        round_names[p.fp_trace_round_o & 3], p.fp_trace_error_o ? "true" : "false");
                    if (fflush(output_) || ferror(output_)) fail("FP trace write failed");
                    pending_.pop_front();
                }
            }
        }
        if (output_ && (p.rst_i || (p.trace_valid_o && p.trace_fn_o == 15 && p.trace_op_o == 0x1ff)))
            pending_.clear();
        return accepted;
    }
    // The caller supplies its architectural stop condition (body cap or halt).
    // A pending job requests CPU hold without freezing/resetting the FPU.
    bool stop(bool cpu_stopped) {
        if (cpu_stopped) {
            if (!output_ || pending_.empty()) return true;
            draining_ = true;
        }
        return draining_ && pending_.empty();
    }
    int finish(int status) const {
        if (output_ && !pending_.empty()) {
            fprintf(stderr, "Unmatched FP issue(s) at exit: %zu\n", pending_.size());
            if (!status) status = 1;
        }
        return failed_ ? 1 : status;
    }
};

template<class Pins> void write_cpu_trace(FILE *file, const Pins &p, const char *writes) {
    if (file) fprintf(file,
        "{\"pc\":%u,\"fn\":%u,\"op\":%u,\"A\":%u,\"B\":%u,\"C\":%u,\"Wptr\":%u,\"writes\":%s}\n",
        uint32_t(p.trace_pc_o), unsigned(p.trace_fn_o), uint32_t(p.trace_op_o),
        uint32_t(p.trace_a_o), uint32_t(p.trace_b_o), uint32_t(p.trace_c_o),
        uint32_t(p.trace_wptr_o), writes);
}
#endif
