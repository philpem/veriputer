// Simulation-only, selective read-only capture of accepted fast-RAM DMA writes.
#pragma once
#include "verilated.h"
#include "verilated_sym_props.h"
#include <cstdint>
#include <stdexcept>
#include <string>

class IspyRamObserver {
    const CData *accepted_ = nullptr, *lanes_ = nullptr;
    const IData *address_ = nullptr, *data_ = nullptr;
    bool captured_ = false;
    uint32_t address_value_ = 0, data_value_ = 0;
    unsigned lanes_value_ = 0;
public:
    void resolve(const char *node_path) {
        const std::string path = std::string(node_path) + ".bram";
        const auto *scope = Verilated::scopeFind(path.c_str());
        if (!scope) throw std::runtime_error("missing ISPY RAM scope: " + path);
        auto signal = [&](const char *name, unsigned bytes) -> const void * {
            const auto *variable = scope->varFind(name);
            if (!variable || variable->entSize() != bytes)
                throw std::runtime_error("missing/invalid ISPY RAM observation: " + path + "." + name);
            return variable->datap();
        };
        accepted_ = static_cast<const CData *>(signal("b_acc_wr", 1));
        address_ = static_cast<const IData *>(signal("eng_mem_addr_i", 4));
        lanes_ = static_cast<const CData *>(signal("eng_mem_wbe_i", 1));
        data_ = static_cast<const IData *>(signal("eng_mem_wdata_i", 4));
    }
    bool capture(bool reset) {
        // mem_core's always block rejects all RAM activity under reset. Its
        // b_acc_wr additionally excludes pending ownership and CPU collisions.
        captured_ = !reset && accepted_ && *accepted_;
        if (captured_) {
            address_value_ = *address_;
            lanes_value_ = *lanes_;
            data_value_ = *data_;
        }
        return captured_;
    }
    template<class Trace> void apply(Trace *trace) {
        if (captured_ && trace)
            trace->note_engine(address_value_, lanes_value_, data_value_);
        captured_ = false;
    }
};
