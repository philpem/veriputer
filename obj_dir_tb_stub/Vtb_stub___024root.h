// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design internal header
// See Vtb_stub.h for the primary calling header

#ifndef VERILATED_VTB_STUB___024ROOT_H_
#define VERILATED_VTB_STUB___024ROOT_H_  // guard

#include "verilated.h"


class Vtb_stub__Syms;

class alignas(VL_CACHE_LINE_BYTES) Vtb_stub___024root final : public VerilatedModule {
  public:

    // DESIGN SPECIFIC STATE
    VL_IN8(clk,0,0);
    VL_IN8(reset,0,0);
    VL_OUT8(mem_wr,0,0);
    VL_OUT8(trace_valid,0,0);
    VL_OUT8(trace_fn,3,0);
    VL_OUT8(done,0,0);
    CData/*2:0*/ tb_stub__DOT__state;
    CData/*0:0*/ __Vtrigprevexpr___TOP__clk__0;
    CData/*0:0*/ __VactContinue;
    VL_OUT(mem_addr,31,0);
    VL_OUT(mem_wdata,31,0);
    VL_IN(mem_rdata,31,0);
    VL_OUT(trace_pc,31,0);
    VL_OUT(trace_op,31,0);
    VL_OUT(trace_a,31,0);
    VL_OUT(trace_b,31,0);
    VL_OUT(trace_c,31,0);
    VL_OUT(trace_wptr,31,0);
    IData/*31:0*/ __VactIterCount;
    VlTriggerVec<1> __VactTriggered;
    VlTriggerVec<1> __VnbaTriggered;

    // INTERNAL VARIABLES
    Vtb_stub__Syms* const vlSymsp;

    // CONSTRUCTORS
    Vtb_stub___024root(Vtb_stub__Syms* symsp, const char* v__name);
    ~Vtb_stub___024root();
    VL_UNCOPYABLE(Vtb_stub___024root);

    // INTERNAL METHODS
    void __Vconfigure(bool first);
};


#endif  // guard
