// Simulation-only, read-only observation of the actual reserved-bank write
// edge. ISPY models use selective ispy_observation.vlt read-only visibility;
// this helper never writes through the discovered addresses.
#pragma once
#include "verilated.h"
#include "verilated_sym_props.h"
#include <stdexcept>
#include <string>

class IspyReservedObserver {
    const CData *enabled_ = nullptr, *lanes_ = nullptr;
    const IData *address_ = nullptr, *data_ = nullptr;
    const CData *cpu_enabled_ = nullptr, *cpu_lanes_ = nullptr;
    const IData *cpu_address_ = nullptr, *cpu_data_ = nullptr;
    bool captured_ = false, cpu_captured_ = false;
    uint32_t cpu_address_value_ = 0, cpu_data_value_ = 0;
    unsigned cpu_lanes_value_ = 0;
    uint32_t address_value_ = 0, data_value_ = 0;
    unsigned lanes_value_ = 0;
public:
    void resolve(const char* path) {
        const auto* scope = Verilated::scopeFind(path);
        if (!scope) {
            throw std::runtime_error(std::string("missing ISPY node scope: ") + path);
        }
        auto signal = [&](const VerilatedScope* owner, const char* name, unsigned bytes) -> const void* {
            const auto* variable = owner->varFind(name);
            if (!variable || variable->entSize() != bytes)
                throw std::runtime_error(std::string("missing/invalid ISPY observation: ") + path + "." + name);
            return variable->datap();
        };
        enabled_ = static_cast<const CData*>(signal(scope, "eng_reg_we", 1));
        lanes_ = static_cast<const CData*>(signal(scope, "eng_reg_wbe", 1));
        address_ = static_cast<const IData*>(signal(scope, "eng_reg_addr", 4));
        data_ = static_cast<const IData*>(signal(scope, "eng_reg_wdata", 4));
        const std::string bank_path=std::string(path)+".core.core_bank";
        const auto* bank=Verilated::scopeFind(bank_path.c_str());
        if (!bank) throw std::runtime_error("missing ISPY CPU bank scope: "+bank_path);
        cpu_enabled_=static_cast<const CData*>(signal(bank,"cpu_we_i",1));
        cpu_lanes_=static_cast<const CData*>(signal(bank,"cpu_wbe_i",1));
        cpu_address_=static_cast<const IData*>(signal(bank,"cpu_addr_i",4));
        cpu_data_=static_cast<const IData*>(signal(bank,"cpu_wdata_i",4));
    }
    bool cpu_offered() const { return cpu_enabled_ && *cpu_enabled_; }
    bool capture(bool reset = false) {
        // core_regs does not gate this physical write port with reset. An
        // already offered boot POKE can still write on the first reset edge.
        captured_ = enabled_ && *enabled_;
        if (captured_) {
            address_value_ = *address_; data_value_ = *data_; lanes_value_ = *lanes_;
        }
        cpu_captured_ = reset && cpu_offered();
        if (cpu_captured_) {
            cpu_address_value_=*cpu_address_;cpu_data_value_=*cpu_data_;
            cpu_lanes_value_=*cpu_lanes_;
        }
        return captured_ || cpu_captured_;
    }
    template<class Trace> void apply(Trace* trace) {
        // core_regs applies the engine port after its CPU port on this edge.
        // Preserve that physical ordering without adding a logical CPU write.
        if (cpu_captured_ && trace)
            trace->note_engine(cpu_address_value_,cpu_lanes_value_,cpu_data_value_);
        cpu_captured_=false;
        if (captured_ && trace) trace->note_engine(address_value_, lanes_value_, data_value_);
        captured_ = false;
    }
};
