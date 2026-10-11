// Host reads use a nominal processor clock, independently of wall-clock speed
// and the RTL timer source. The harness calls progress after capturing all
// bytes at a rising edge, so the deadline itself is inclusive.
#ifndef ISPY_READ_PROTOCOL_H_
#define ISPY_READ_PROTOCOL_H_

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <limits>
#include <vector>

class IspyReadProtocol {
 public:
    bool demand() const { return demand_; }
    bool ready() const { return !bytes_.empty(); }
    bool active() const { return active_; }
    uint64_t deadline() const { return deadline_; }

    bool negotiate() {
        if (demand_) return false;
        demand_ = true;
        return true;
    }

    bool start(uint32_t count, uint64_t timeout_us, uint64_t clock_mhz,
               uint64_t cycle) {
        if (!demand_ || active_ || clock_mhz == 0) return false;
        const uint64_t limit = std::numeric_limits<uint64_t>::max();
        const uint64_t duration = timeout_us > limit / clock_mhz
                                  ? limit : timeout_us * clock_mhz;
        deadline_ = duration > limit - cycle ? limit : cycle + duration;
        remaining_ = count;
        active_ = true;
        if (std::getenv("ISPYSOCK_DEBUG"))
            std::fprintf(stderr, "READ start=%llu deadline=%llu count=%u clock_mhz=%llu\n",
                         static_cast<unsigned long long>(cycle),
                         static_cast<unsigned long long>(deadline_), count,
                         static_cast<unsigned long long>(clock_mhz));
        return true;
    }

    void capture(uint8_t byte, uint64_t cycle) {
        bytes_.push_back({byte, cycle});
    }

    // emit(type, payload, length) queues the existing u16-framed replies.
    template <typename Emit>
    void progress(uint64_t cycle, Emit emit) {
        if (!active_) return;
        while (remaining_ && !bytes_.empty() && bytes_.front().cycle <= deadline_) {
            std::vector<uint8_t> chunk;
            const uint32_t count = std::min<uint32_t>(remaining_, 65535);
            while (chunk.size() < count && !bytes_.empty() &&
                   bytes_.front().cycle <= deadline_) {
                chunk.push_back(bytes_.front().byte);
                bytes_.pop_front();
            }
            remaining_ -= static_cast<uint32_t>(chunk.size());
            emit('d', chunk.data(), static_cast<int>(chunk.size()));
        }
        if (remaining_ == 0 || cycle >= deadline_) {
            const uint8_t status = remaining_ == 0 ? 0 : 1;
            emit('t', &status, 1);
            if (std::getenv("ISPYSOCK_DEBUG"))
                std::fprintf(stderr, "READ %s cycle=%llu deadline=%llu remaining=%u\n",
                             status == 0 ? "complete" : "expired",
                             static_cast<unsigned long long>(cycle),
                             static_cast<unsigned long long>(deadline_), remaining_);
            active_ = false;
        }
    }

 private:
    struct Byte { uint8_t byte; uint64_t cycle; };
    std::deque<Byte> bytes_;
    bool demand_ = false;
    bool active_ = false;
    uint32_t remaining_ = 0;
    uint64_t deadline_ = 0;
};
#endif  // ISPY_READ_PROTOCOL_H_
