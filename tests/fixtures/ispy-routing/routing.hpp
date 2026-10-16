
#include "Vispy_net.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <initializer_list>

struct Edge { int a, la, b, lb; };
static void drive(Vispy_net &m, int node, uint32_t value) {
    if (node == 0) m.load0_data_i = value;
    else if (node == 1) m.load1_data_i = value;
    else m.load2_data_i = value;
}
static uint32_t data(Vispy_net &m, int node) {
    return node == 0 ? m.trace0_a_o : node == 1 ? m.trace1_a_o : m.trace2_a_o;
}
static uint32_t lanes(Vispy_net &m, int node) {
    return node == 0 ? m.trace0_b_o : node == 1 ? m.trace1_b_o : m.trace2_b_o;
}
int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    Vispy_net m;
#if NET_TOPOLOGY == 2
    Edge edges[] = {{0,1,1,2}, {0,2,1,1}};
#elif NET_TOPOLOGY == 3
    Edge edges[] = {{0,1,1,2}, {1,1,2,2}, {2,1,0,2}};
#else
    Edge edges[] = {{0,1,1,3}, {0,2,1,2}, {0,3,1,1}};
#endif
    for (auto edge : edges) for (int reverse = 0; reverse < 2; ++reverse) {
        int tx = reverse ? edge.b : edge.a, tl = reverse ? edge.lb : edge.la;
        int rx = reverse ? edge.a : edge.b, rl = reverse ? edge.la : edge.lb;
        for (uint32_t byte : {0xaau, 0x00u, 0x53u, 0x96u}) {
            for (int node = 0; node < 3; ++node) drive(m, node, 0);
            drive(m, tx, (byte << (8 * tl)) | (1u << (tl - 1)));
            // Withhold ACK, pulse an unrelated RX lane, then ACK the byte.
            for (int phase = 0; phase < 4; ++phase) {
                int ack_link = phase == 1 ? rl % 3 + 1 : rl;
                drive(m, rx, phase == 1 || phase == 2 ? 1u << (ack_link + 2) : 0);
                m.eval();
                bool valid = (lanes(m, rx) >> (rl - 1)) & 1;
                uint32_t received = (data(m, rx) >> (8 * (rl - 1))) & 255;
                bool ack = (lanes(m, tx) >> (tl + 2)) & 1;
                if (!valid || received != byte || ack != (phase == 2)) {
                    fprintf(stderr, "topology=%d n%d.L%d -> n%d.L%d byte=%02x "
                            "phase=%d received=%02x valid=%d ack=%d expected_ack=%d\n",
                            NET_TOPOLOGY, tx, tl, rx, rl, byte, phase,
                            received, valid, ack, phase == 2);
                    return 1;
                }
            }
        }
    }
    puts("bidirectional data/valid/ACK routing passed");
    return 0;
}
