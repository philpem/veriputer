// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design internal header
// See Vt425_top.h for the primary calling header

#ifndef VERILATED_VT425_TOP___024ROOT_H_
#define VERILATED_VT425_TOP___024ROOT_H_  // guard

#include "verilated.h"


class Vt425_top__Syms;

class alignas(VL_CACHE_LINE_BYTES) Vt425_top___024root final : public VerilatedModule {
  public:

    // DESIGN SPECIFIC STATE
    VL_IN8(clk,0,0);
    VL_IN8(reset,0,0);
    VL_IN8(load_en,0,0);
    VL_OUT8(trace_valid,0,0);
    VL_OUT8(trace_fn,3,0);
    VL_OUT8(wr_valid,0,0);
    VL_OUT8(error,0,0);
    CData/*0:0*/ t425_top__DOT__ram_wr;
    CData/*1:0*/ t425_top__DOT__core__DOT__ibyte;
    CData/*1:0*/ t425_top__DOT__core__DOT__fetch_ibyte;
    CData/*0:0*/ t425_top__DOT__core__DOT__insn_first;
    CData/*3:0*/ t425_top__DOT__core__DOT__exe_fn;
    CData/*1:0*/ t425_top__DOT__core__DOT__call_idx;
    CData/*2:0*/ t425_top__DOT__core__DOT__state;
    CData/*7:0*/ t425_top__DOT__core__DOT__dbyte;
    CData/*0:0*/ __VstlFirstIteration;
    CData/*0:0*/ __Vtrigprevexpr___TOP__clk__0;
    CData/*0:0*/ __VactContinue;
    VL_IN16(load_widx,9,0);
    VL_IN(load_data,31,0);
    VL_OUT(trace_pc,31,0);
    VL_OUT(trace_op,31,0);
    VL_OUT(trace_a,31,0);
    VL_OUT(trace_b,31,0);
    VL_OUT(trace_c,31,0);
    VL_OUT(trace_wptr,31,0);
    VL_OUT(wr_addr,31,0);
    VL_OUT(wr_data,31,0);
    IData/*31:0*/ t425_top__DOT__ram_rdata;
    IData/*31:0*/ t425_top__DOT__ram_waddr;
    IData/*31:0*/ t425_top__DOT__ram_wdata;
    IData/*31:0*/ t425_top__DOT__core__DOT__areg;
    IData/*31:0*/ t425_top__DOT__core__DOT__breg;
    IData/*31:0*/ t425_top__DOT__core__DOT__creg;
    IData/*31:0*/ t425_top__DOT__core__DOT__wptr;
    IData/*31:0*/ t425_top__DOT__core__DOT__oreg;
    IData/*31:0*/ t425_top__DOT__core__DOT__ireg;
    IData/*31:0*/ t425_top__DOT__core__DOT__ibase;
    IData/*31:0*/ t425_top__DOT__core__DOT__fetch_addr;
    IData/*31:0*/ t425_top__DOT__core__DOT__insn_pc;
    IData/*31:0*/ t425_top__DOT__core__DOT__exe_op;
    IData/*31:0*/ t425_top__DOT__core__DOT__exe_next;
    IData/*31:0*/ t425_top__DOT__core__DOT__rd_addr;
    IData/*31:0*/ t425_top__DOT__core__DOT__op_now;
    IData/*31:0*/ t425_top__DOT__core__DOT__next_now;
    IData/*31:0*/ t425_top__DOT__core__DOT__pc_now;
    IData/*31:0*/ t425_top__DOT__core__DOT__tgt_now;
    IData/*31:0*/ t425_top__DOT__core__DOT__a_local;
    IData/*31:0*/ t425_top__DOT__core__DOT__a_nonloc;
    IData/*31:0*/ t425_top__DOT__core__DOT__tgt_latch;
    IData/*31:0*/ __VactIterCount;
    QData/*32:0*/ t425_top__DOT__core__DOT__adc_sum;
    VlUnpacked<IData/*31:0*/, 1024> t425_top__DOT__ram__DOT__mem;
    VlTriggerVec<1> __VstlTriggered;
    VlTriggerVec<1> __VactTriggered;
    VlTriggerVec<1> __VnbaTriggered;

    // INTERNAL VARIABLES
    Vt425_top__Syms* const vlSymsp;

    // CONSTRUCTORS
    Vt425_top___024root(Vt425_top__Syms* symsp, const char* v__name);
    ~Vt425_top___024root();
    VL_UNCOPYABLE(Vt425_top___024root);

    // INTERNAL METHODS
    void __Vconfigure(bool first);
};


#endif  // guard
