#include "Vt805_fp_special.h"
#include "verilated.h"
#include <cstdint>
#include <iostream>

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    Vt805_fp_special dut;
    unsigned op, precision;
    uint64_t a, b;
    while (std::cin >> std::dec >> op >> precision >> std::hex >> a >> b) {
        dut.op_i = op;
        dut.double_i = precision == 64;
        dut.a_i = a;
        dut.b_i = b;
        dut.eval();
        std::cout << unsigned(dut.handled_o) << ' ' << std::hex << dut.result_o
                  << ' ' << unsigned(dut.error_o) << '\n';
    }
    return 0;
}
