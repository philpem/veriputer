// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Symbol table internal header
//
// Internal details; most calling programs do not need this header,
// unless using verilator public meta comments.

#ifndef VERILATED_VT425_TOP__SYMS_H_
#define VERILATED_VT425_TOP__SYMS_H_  // guard

#include "verilated.h"

// INCLUDE MODEL CLASS

#include "Vt425_top.h"

// INCLUDE MODULE CLASSES
#include "Vt425_top___024root.h"

// SYMS CLASS (contains all model state)
class alignas(VL_CACHE_LINE_BYTES)Vt425_top__Syms final : public VerilatedSyms {
  public:
    // INTERNAL STATE
    Vt425_top* const __Vm_modelp;
    VlDeleter __Vm_deleter;
    bool __Vm_didInit = false;

    // MODULE INSTANCE STATE
    Vt425_top___024root            TOP;

    // CONSTRUCTORS
    Vt425_top__Syms(VerilatedContext* contextp, const char* namep, Vt425_top* modelp);
    ~Vt425_top__Syms();

    // METHODS
    const char* name() { return TOP.name(); }
};

#endif  // guard
