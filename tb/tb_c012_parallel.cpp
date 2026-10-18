// C012 host-bus transactions against a held-valid parallel peer.
#include "Vc012_parallel.h"
#include "verilated.h"
#include <cstdio>
#include <stdexcept>
#include <string>

static void require(bool condition, const char *message) {
    if (!condition) throw std::runtime_error(message);
}

struct Host {
    Vc012_parallel m;
    unsigned acks = 0;
    bool retire_rx = true;

    void tick(unsigned n = 1) {
        while (n--) {
            m.clk_i = 0; m.eval();
            bool ack = m.lnk_rx_ack_o;
            if (ack) ++acks;
            m.clk_i = 1; m.eval();
            if (ack && retire_rx) m.lnk_rx_valid_i = 0;
            m.clk_i = 0; m.eval();
        }
    }
    void reset() {
        m.clk_i = 0; m.rst_i = 1; m.d_i = 0;
        m.rs_i = 0; m.rnotw_i = 1; m.cs_n_i = 1;
        m.lnk_tx_ack_i = 0; m.lnk_rx_valid_i = 0; m.lnk_rx_d_i = 0;
        tick(4); m.rst_i = 0; tick(); acks = 0;
    }
    void write(unsigned rs, unsigned data) {
        m.rs_i = rs; m.rnotw_i = 0; m.d_i = data;
        tick(); m.cs_n_i = 0; tick(); m.cs_n_i = 1; tick(2);
    }
    unsigned read(unsigned rs, unsigned hold = 2) {
        m.rs_i = rs; m.rnotw_i = 1;
        tick(); m.cs_n_i = 0; tick();
        require(m.d_oe, "read register did not drive host bus");
        unsigned result = m.d_o;
        tick(hold); m.cs_n_i = 1; tick(2);
        require(!m.d_oe, "deselected adaptor drives host bus");
        return result;
    }
    void acknowledge_tx() {
        require(m.lnk_tx_valid_o, "no transmit byte to acknowledge");
        m.lnk_tx_ack_i = 1; tick(); m.lnk_tx_ack_i = 0; tick();
        require(!m.lnk_tx_valid_o, "transmit valid survived acknowledgement");
    }
};

static void backpressure() {
    Host h; h.reset();
    require(h.read(3) == 1, "reset output status is not ready");
    h.write(3, 2);
    require(h.m.output_int_o, "ready interrupt not enabled");
    h.write(1, 0xa5);
    require(!h.m.output_int_o, "output interrupt set while busy");
    for (unsigned i = 0; i < 80; ++i) {
        require(h.m.lnk_tx_valid_o && h.m.lnk_tx_d_o == 0xa5,
                "stalled transmit byte was dropped or changed");
        h.tick();
    }
    require(h.read(3) == 2, "output-ready set before peer consumption");
    h.acknowledge_tx();
    require(h.read(3) == 3 && h.m.output_int_o,
            "peer acknowledgement did not restore ready interrupt");
    h.tick(20);
    require(!h.m.lnk_tx_valid_o, "transmitted byte was duplicated");
}

static void receive() {
    Host h; h.reset(); h.write(2, 2);
    for (unsigned round = 0; round < 3; ++round) {
        h.m.lnk_rx_d_i = 0x66; h.m.lnk_rx_valid_i = 1; h.tick(12);
        require(h.read(2) == 3 && h.m.input_int_o,
                "received byte did not set input status/interrupt");
        require(h.acks == round, "receive acknowledged before host read");
        require(h.read(0, 12) == 0x66, "host read wrong received byte");
        require(h.acks == round + 1, "held host read did not ack exactly once");
        h.tick(8);
        require(h.read(2) == 2 && !h.m.input_int_o,
                "consumed receive byte was duplicated");
        h.read(0);
        require(h.acks == round + 1, "empty input read acknowledged twice");
        // Release the peer between bytes; minimum_gap_receive below checks
        // the shortest legal interval separately.
        h.m.lnk_rx_valid_i = 0; h.tick();
    }
}

static void continuous_receive() {
    Host h; h.reset(); h.retire_rx = false;
    // link_boot keeps valid asserted for consecutive peek response bytes.
    // Identical data must not be used as a substitute for the handshake.
    h.m.lnk_rx_d_i = 0x5a; h.m.lnk_rx_valid_i = 1;
    for (unsigned i = 0; i < 16; ++i) {
        require(h.read(2) & 1, "continuous-valid byte not received");
        require(h.read(0) == 0x5a, "continuous-valid byte changed");
        require(h.acks == i + 1, "continuous-valid ack count mismatch");
    }
    h.m.lnk_rx_valid_i = 0; h.tick(2);
    require(!(h.read(2) & 1), "final continuous-valid byte duplicated");
    h.read(0);
    require(h.acks == 16, "empty read repeated continuous-valid ack");
}

static void minimum_gap_receive() {
    Host h; h.reset();
    for (unsigned i = 0; i < 16; ++i) {
        h.m.lnk_rx_d_i = 0x83; h.m.lnk_rx_valid_i = 1;
        require(h.read(0) == 0x83, "minimum-gap identical byte lost");
        require(h.acks == i + 1, "minimum-gap byte ack count mismatch");
        // read() returns immediately after the peer sampled ACK and dropped
        // valid. The peer waits precisely one low-valid sampling edge.
        h.tick();
    }
    require(!(h.read(2) & 1), "minimum-gap byte duplicated");
}

static void held_read() {
    Host h; h.reset();
    h.m.lnk_rx_d_i = 0x53; h.m.lnk_rx_valid_i = 1; h.tick(2);
    h.m.rs_i = 0; h.m.rnotw_i = 1; h.tick();
    h.m.cs_n_i = 0; h.tick();
    for (unsigned i = 0; i < 40; ++i) {
        require(h.m.d_oe && h.m.d_o == 0x53,
                "input data changed during held host read");
        require(!h.m.lnk_rx_ack_o, "peer acknowledged before host deselection");
        h.tick();
    }
    h.m.cs_n_i = 1;
    // Model a peer that releases valid on the first possible ack edge,
    // then supplies its next byte after exactly one valid-low cycle.
    for (unsigned timeout = 0; !h.m.lnk_rx_ack_o; ++timeout) {
        require(timeout < 8, "read completion did not acknowledge peer");
        h.tick();
    }
    h.tick(); h.m.lnk_rx_valid_i = 0; h.tick();
    h.m.lnk_rx_d_i = 0xa7; h.m.lnk_rx_valid_i = 1; h.tick();
    require(h.read(0) == 0xa7, "immediate next peer byte was lost");
    require(h.acks == 2, "held read or next byte duplicated an ack");
}

static void duplex() {
    Host h; h.reset(); h.write(2, 2); h.write(3, 2);
    for (unsigned i = 0; i < 256; ++i) {
        unsigned tx = (i * 37) & 255, rx = (i * 19 + 3) & 255;
        require(h.read(3) == 3, "stream output was not ready");
        h.m.lnk_rx_d_i = rx; h.m.lnk_rx_valid_i = 1;
        h.write(1, tx);
        h.tick(i % 7);
        require(h.m.lnk_tx_valid_o && h.m.lnk_tx_d_o == tx,
                "duplex transmit data mismatch");
        require(h.m.input_int_o && !h.m.output_int_o,
                "duplex interrupt flags interfere");
        require(h.read(0) == rx, "duplex receive data mismatch");
        require(h.acks == i + 1, "duplex receive ack count mismatch");
        h.m.lnk_rx_valid_i = 0;
        h.acknowledge_tx();
    }
}

static void reset_pending() {
    Host h; h.reset(); h.write(2, 2); h.write(3, 2);
    h.m.lnk_rx_d_i = 0x42; h.m.lnk_rx_valid_i = 1;
    h.write(1, 0x91);
    require(h.m.lnk_tx_valid_o && h.m.input_int_o,
            "reset scenario did not have pending traffic");
    h.reset();
    require(!h.m.lnk_tx_valid_o && !h.m.lnk_rx_ack_o &&
            !h.m.input_int_o && !h.m.output_int_o && !h.m.d_oe,
            "reset retained traffic, interrupt or bus drive");
    require(h.read(2) == 0 && h.read(3) == 1, "reset status mismatch");
    h.tick(20);
    require(h.acks == 0 && !h.m.lnk_tx_valid_o, "reset replayed stale traffic");
    h.write(1, 0x25); h.acknowledge_tx();
    h.m.lnk_rx_valid_i = 1; h.m.lnk_rx_d_i = 0x37; h.tick();
    require(h.read(0) == 0x37 && h.acks == 1, "traffic failed after reset");
    h.tick();
    h.m.lnk_rx_valid_i = 1; h.m.lnk_rx_d_i = 0x58; h.tick();
    h.m.rs_i = 0; h.m.rnotw_i = 1; h.m.cs_n_i = 0; h.tick(4);
    require(!h.m.lnk_rx_ack_o, "held read unexpectedly retired before reset");
    h.reset(); h.tick(20);
    require(h.acks == 0 && !(h.read(2) & 1),
            "reset retained a deferred host-read acknowledgement");
}

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    try {
        std::string scenario = argc > 1 ? argv[1] : "";
        if (scenario == "backpressure") backpressure();
        else if (scenario == "receive") receive();
        else if (scenario == "held_read") held_read();
        else if (scenario == "continuous_receive") continuous_receive();
        else if (scenario == "minimum_gap_receive") minimum_gap_receive();
        else if (scenario == "duplex") duplex();
        else if (scenario == "reset") reset_pending();
        else throw std::runtime_error("unknown scenario");
        std::printf("PASS %s\n", scenario.c_str());
    } catch (const std::exception &e) {
        std::fprintf(stderr, "FAIL: %s\n", e.what()); return 1;
    }
    return 0;
}
