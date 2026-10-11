// Independent cycle-boundary checks of the actual shared demand-read helper.
// Expected bytes/statuses are literal, not a second deadline implementation.
#include "ispy_read_protocol.h"
#include <cstdio>
#include <cstdlib>
#include <chrono>
#include <thread>

#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "%d: %s\n", __LINE__, #expr); std::exit(2); } } while (0)
struct Frame {
    uint8_t kind;
    std::vector<uint8_t> bytes;
    bool operator==(const Frame &other) const { return kind == other.kind && bytes == other.bytes; }
};
struct Peer {
    IspyReadProtocol read;
    std::vector<Frame> frames;
    Peer() { CHECK(read.negotiate()); }
    void progress(uint64_t cycle) {
        read.progress(cycle, [&](uint8_t kind, const uint8_t *data, int count) {
            CHECK(count >= 0 && count <= 65535);
            frames.push_back({kind, {data, data + count}});
        });
    }
    void expected(std::initializer_list<Frame> wanted) { CHECK(frames == std::vector<Frame>(wanted)); }
};

static void boundary(uint64_t byte_cycle) {
    Peer p;
    CHECK(p.read.start(1, 5, 20, 100));
    CHECK(p.read.deadline() == 200);
    p.read.capture('A', byte_cycle);
    p.progress(byte_cycle);
    if (byte_cycle <= 200) {
        p.expected({{'d', {'A'}}, {'t', {0}}});
        CHECK(!p.read.ready());
    } else {
        p.expected({{'t', {1}}});
        CHECK(p.read.ready());
        // A byte after the first deadline remains available to the next read.
        CHECK(p.read.start(1, 0, 20, 201));
        p.progress(201);
        p.expected({{'t', {1}}, {'d', {'A'}}, {'t', {0}}});
    }
    CHECK(!p.read.active());
}

static std::vector<Frame> partial(bool slow) {
    Peer p;
    CHECK(p.read.start(3, 5, 20, 100));
    for (uint64_t cycle : {150u, 190u, 200u}) {
        if (slow) std::this_thread::sleep_for(std::chrono::milliseconds(10));
        if (cycle == 150) p.read.capture('A', cycle);
        if (cycle == 190) p.read.capture('B', cycle);
        p.progress(cycle);
        CHECK(p.read.deadline() == 200);  // Progress never extends the deadline.
    }
    p.expected({{'d', {'A'}}, {'d', {'B'}}, {'t', {1}}});
    CHECK(!p.read.active());
    return p.frames;
}

int main() {
    boundary(199); boundary(200); boundary(201);
    CHECK(partial(false) == partial(true));
    Peer empty;
    CHECK(empty.read.start(1, 5, 20, 100));
    empty.progress(199); CHECK(empty.frames.empty());
    empty.progress(200); empty.expected({{'t', {1}}});
    Peer queued;
    queued.read.capture('X', 10); queued.read.capture('Y', 11);
    CHECK(queued.read.ready()); CHECK(queued.read.ready()); // Nonconsuming peek.
    CHECK(queued.read.start(1, 0, 20, 20)); queued.progress(20);
    CHECK(queued.read.ready());
    CHECK(queued.read.start(1, 0, 20, 20)); queued.progress(20);
    queued.expected({{'d', {'X'}}, {'t', {0}}, {'d', {'Y'}}, {'t', {0}}});
    CHECK(!queued.read.ready());
    Peer zero;
    CHECK(zero.read.start(0, 0, 20, 10)); zero.progress(10);
    zero.expected({{'t', {0}}});
    Peer large;
    for (unsigned n = 0; n < 65536; ++n) large.read.capture(0x5a, 10);
    CHECK(large.read.start(65536, 1, 20, 10)); large.progress(10);
    CHECK(large.frames.size() == 3);
    CHECK(large.frames[0].kind == 'd' && large.frames[0].bytes.size() == 65535);
    CHECK(large.frames[1].kind == 'd' && large.frames[1].bytes == std::vector<uint8_t>{0x5a});
    CHECK(large.frames[2] == (Frame{'t', {0}}));
    IspyReadProtocol invalid;
    CHECK(!invalid.start(1, 1, 20, 0));
    CHECK(invalid.negotiate()); CHECK(!invalid.negotiate());
    CHECK(!invalid.start(1, 1, 0, 0));
    CHECK(invalid.start(1, 1, 20, 0)); CHECK(!invalid.start(1, 1, 20, 0));
    Peer overflow;
    CHECK(overflow.read.start(1, UINT64_MAX, 20, UINT64_MAX - 10));
    CHECK(overflow.read.deadline() == UINT64_MAX);
    overflow.progress(UINT64_MAX); overflow.expected({{'t', {1}}});
}
