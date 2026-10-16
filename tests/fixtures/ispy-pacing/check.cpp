#include "Vispy_lane_delay.h"
#include "verilated.h"
#include <cassert>
#include <initializer_list>
int main() {
    Vispy_lane_delay m;
    auto tick = [&]() { m.clk_i=0; m.eval(); m.clk_i=1; m.eval();
                       m.clk_i=0; m.eval(); };
    for (unsigned delay : {0u,14u,28u,56u}) {
        m.delay_i=delay; m.valid_i=0; m.ack_i=0; m.rst_i=1; tick();
        m.rst_i=0; m.valid_i=1; m.eval();
        for (unsigned age=0; age<delay; ++age) {
            assert(!m.ready_o); tick();
        }
        assert(m.ready_o);
        // Receiver backpressure must leave the matured byte available.
        for (int i=0;i<7;++i) { tick(); assert(m.ready_o); }
        m.ack_i=1; tick(); m.ack_i=0; m.eval();
        assert(m.ready_o == (delay==0));
        // A continuously valid next byte receives a fresh full delay.
        for (unsigned age=0; age<delay; ++age) {
            assert(!m.ready_o); tick();
        }
        assert(m.ready_o);
        m.rst_i=1; tick(); m.rst_i=0; m.eval();
        assert(m.ready_o == (delay==0));
        m.valid_i=0; tick(); m.valid_i=1; m.eval();
        assert(m.ready_o == (delay==0));
    }
    m.final();
}
