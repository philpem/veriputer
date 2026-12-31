#include "Vt805_fp_convert_datapath.h"
#include <cstdio>
#include <stdexcept>

int main() {
    constexpr unsigned int_load = 0;
    Vt805_fp_convert_datapath dut;
    auto edge = [&]() { dut.clk_i = 1; dut.eval(); dut.clk_i = 0; dut.eval(); };
    dut.start_i = 0; dut.rst_i = 1; edge();
    if (dut.ready_o) throw std::runtime_error("reset did not cancel conversion");
    dut.rst_i = 0;
    unsigned op, source, target, unsign, mode, extended;
    unsigned long long bits, shadow;
    while (std::scanf("%u %llx %u %u %u %u %u %llx", &op, &bits, &source,
                      &target, &unsign, &mode, &extended, &shadow) == 8) {
        // Decouple the unused source from the expected operand so the same
        // numeric corpus detects a conversion connected to the wrong port.
        dut.op_i = op;
        dut.a_i = op == int_load ? ~bits : bits;
        dut.integer_data_i = static_cast<unsigned>(op == int_load ? bits : ~bits);
        dut.source_double_i = source; dut.target_double_i = target;
        dut.unsigned_i = unsign; dut.round_i = mode;
        dut.extended_i = extended; dut.extended_data_i = shadow;
        dut.start_i = 1; edge();
        // Every live operand/control changes after acceptance. The pack stage
        // must use the captured job, including precision, mode and bypass data.
        dut.start_i = 0;
        dut.op_i = op ^ 15;
        dut.a_i = ~dut.a_i;
        dut.integer_data_i = ~dut.integer_data_i;
        dut.source_double_i = !source; dut.target_double_i = !target;
        dut.unsigned_i = !unsign; dut.round_i = mode ^ 3;
        dut.extended_i = !extended; dut.extended_data_i = ~shadow; dut.eval();
        if (!dut.ready_o) throw std::runtime_error("missing registered conversion");
        std::printf("%016llx %u\n", (unsigned long long)dut.result_o,
                    (unsigned)dut.error_o);
        edge();
        if (dut.ready_o) throw std::runtime_error("duplicate conversion completion");
        // Launch then reset before the consumer edge; stale ready must vanish.
        dut.start_i = 1; edge();
        dut.start_i = 0; dut.rst_i = 1; edge(); dut.rst_i = 0;
        if (dut.ready_o) throw std::runtime_error("reset retained pending conversion");
    }
}
