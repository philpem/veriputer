#include "Vt805_fp_convert.h"
#include <cstdio>
int main() {
    Vt805_fp_convert dut;
    unsigned op, source, target, unsign, mode, extended;
    unsigned long long bits, shadow;
    while (std::scanf("%u %llx %u %u %u %u %u %llx", &op, &bits, &source,
                     &target, &unsign, &mode, &extended, &shadow) == 8) {
        dut.op_i = op; dut.a_i = bits;
        dut.source_double_i = source; dut.target_double_i = target;
        dut.unsigned_i = unsign; dut.round_i = mode;
        dut.extended_i = extended; dut.extended_data_i = shadow; dut.eval();
        std::printf("%016llx %u\n", (unsigned long long)dut.result_o,
                    (unsigned)dut.error_o);
    }
    return 0;
}
