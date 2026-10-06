// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See Vt425_top.h for the primary calling header

#include "Vt425_top__pch.h"
#include "Vt425_top___024root.h"

void Vt425_top___024root___eval_act(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval_act\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

void Vt425_top___024root___nba_sequent__TOP__0(Vt425_top___024root* vlSelf);

void Vt425_top___024root___eval_nba(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval_nba\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if ((1ULL & vlSelfRef.__VnbaTriggered.word(0U))) {
        Vt425_top___024root___nba_sequent__TOP__0(vlSelf);
    }
}

VL_INLINE_OPT void Vt425_top___024root___nba_sequent__TOP__0(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___nba_sequent__TOP__0\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Init
    CData/*0:0*/ __Vfunc_t425_top__DOT__core__DOT__ram_ok__0__Vfuncout;
    __Vfunc_t425_top__DOT__core__DOT__ram_ok__0__Vfuncout = 0;
    IData/*31:0*/ __Vfunc_t425_top__DOT__core__DOT__ram_ok__0__a;
    __Vfunc_t425_top__DOT__core__DOT__ram_ok__0__a = 0;
    CData/*0:0*/ __Vfunc_t425_top__DOT__core__DOT__ram_ok__1__Vfuncout;
    __Vfunc_t425_top__DOT__core__DOT__ram_ok__1__Vfuncout = 0;
    IData/*31:0*/ __Vfunc_t425_top__DOT__core__DOT__ram_ok__1__a;
    __Vfunc_t425_top__DOT__core__DOT__ram_ok__1__a = 0;
    CData/*0:0*/ __Vfunc_t425_top__DOT__core__DOT__ram_ok__2__Vfuncout;
    __Vfunc_t425_top__DOT__core__DOT__ram_ok__2__Vfuncout = 0;
    IData/*31:0*/ __Vfunc_t425_top__DOT__core__DOT__ram_ok__2__a;
    __Vfunc_t425_top__DOT__core__DOT__ram_ok__2__a = 0;
    CData/*0:0*/ __Vfunc_t425_top__DOT__core__DOT__ram_ok__3__Vfuncout;
    __Vfunc_t425_top__DOT__core__DOT__ram_ok__3__Vfuncout = 0;
    IData/*31:0*/ __Vfunc_t425_top__DOT__core__DOT__ram_ok__3__a;
    __Vfunc_t425_top__DOT__core__DOT__ram_ok__3__a = 0;
    CData/*0:0*/ __Vfunc_t425_top__DOT__core__DOT__ram_ok__4__Vfuncout;
    __Vfunc_t425_top__DOT__core__DOT__ram_ok__4__Vfuncout = 0;
    IData/*31:0*/ __Vfunc_t425_top__DOT__core__DOT__ram_ok__4__a;
    __Vfunc_t425_top__DOT__core__DOT__ram_ok__4__a = 0;
    CData/*2:0*/ __Vdly__t425_top__DOT__core__DOT__state;
    __Vdly__t425_top__DOT__core__DOT__state = 0;
    IData/*31:0*/ __Vdly__t425_top__DOT__core__DOT__fetch_addr;
    __Vdly__t425_top__DOT__core__DOT__fetch_addr = 0;
    CData/*1:0*/ __Vdly__t425_top__DOT__core__DOT__fetch_ibyte;
    __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0;
    CData/*0:0*/ __Vdly__t425_top__DOT__core__DOT__insn_first;
    __Vdly__t425_top__DOT__core__DOT__insn_first = 0;
    IData/*31:0*/ __Vdly__t425_top__DOT__core__DOT__areg;
    __Vdly__t425_top__DOT__core__DOT__areg = 0;
    IData/*31:0*/ __Vdly__t425_top__DOT__core__DOT__breg;
    __Vdly__t425_top__DOT__core__DOT__breg = 0;
    IData/*31:0*/ __Vdly__t425_top__DOT__core__DOT__creg;
    __Vdly__t425_top__DOT__core__DOT__creg = 0;
    IData/*31:0*/ __Vdly__t425_top__DOT__core__DOT__wptr;
    __Vdly__t425_top__DOT__core__DOT__wptr = 0;
    CData/*1:0*/ __Vdly__t425_top__DOT__core__DOT__call_idx;
    __Vdly__t425_top__DOT__core__DOT__call_idx = 0;
    CData/*1:0*/ __Vdly__t425_top__DOT__core__DOT__ibyte;
    __Vdly__t425_top__DOT__core__DOT__ibyte = 0;
    IData/*31:0*/ __Vdly__t425_top__DOT__core__DOT__insn_pc;
    __Vdly__t425_top__DOT__core__DOT__insn_pc = 0;
    IData/*31:0*/ __VdlyVal__t425_top__DOT__ram__DOT__mem__v0;
    __VdlyVal__t425_top__DOT__ram__DOT__mem__v0 = 0;
    SData/*9:0*/ __VdlyDim0__t425_top__DOT__ram__DOT__mem__v0;
    __VdlyDim0__t425_top__DOT__ram__DOT__mem__v0 = 0;
    CData/*0:0*/ __VdlySet__t425_top__DOT__ram__DOT__mem__v0;
    __VdlySet__t425_top__DOT__ram__DOT__mem__v0 = 0;
    IData/*31:0*/ __VdlyVal__t425_top__DOT__ram__DOT__mem__v1;
    __VdlyVal__t425_top__DOT__ram__DOT__mem__v1 = 0;
    SData/*9:0*/ __VdlyDim0__t425_top__DOT__ram__DOT__mem__v1;
    __VdlyDim0__t425_top__DOT__ram__DOT__mem__v1 = 0;
    CData/*0:0*/ __VdlySet__t425_top__DOT__ram__DOT__mem__v1;
    __VdlySet__t425_top__DOT__ram__DOT__mem__v1 = 0;
    // Body
    __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = vlSelfRef.t425_top__DOT__core__DOT__fetch_ibyte;
    __Vdly__t425_top__DOT__core__DOT__insn_first = vlSelfRef.t425_top__DOT__core__DOT__insn_first;
    __Vdly__t425_top__DOT__core__DOT__breg = vlSelfRef.t425_top__DOT__core__DOT__breg;
    __Vdly__t425_top__DOT__core__DOT__creg = vlSelfRef.t425_top__DOT__core__DOT__creg;
    __Vdly__t425_top__DOT__core__DOT__call_idx = vlSelfRef.t425_top__DOT__core__DOT__call_idx;
    __Vdly__t425_top__DOT__core__DOT__insn_pc = vlSelfRef.t425_top__DOT__core__DOT__insn_pc;
    __Vdly__t425_top__DOT__core__DOT__wptr = vlSelfRef.t425_top__DOT__core__DOT__wptr;
    __Vdly__t425_top__DOT__core__DOT__fetch_addr = vlSelfRef.t425_top__DOT__core__DOT__fetch_addr;
    __Vdly__t425_top__DOT__core__DOT__areg = vlSelfRef.t425_top__DOT__core__DOT__areg;
    __Vdly__t425_top__DOT__core__DOT__state = vlSelfRef.t425_top__DOT__core__DOT__state;
    __Vdly__t425_top__DOT__core__DOT__ibyte = vlSelfRef.t425_top__DOT__core__DOT__ibyte;
    __VdlySet__t425_top__DOT__ram__DOT__mem__v0 = 0U;
    __VdlySet__t425_top__DOT__ram__DOT__mem__v1 = 0U;
    if (vlSelfRef.load_en) {
        __VdlyVal__t425_top__DOT__ram__DOT__mem__v0 
            = vlSelfRef.load_data;
        __VdlyDim0__t425_top__DOT__ram__DOT__mem__v0 
            = vlSelfRef.load_widx;
        __VdlySet__t425_top__DOT__ram__DOT__mem__v0 = 1U;
    } else if (vlSelfRef.t425_top__DOT__ram_wr) {
        __VdlyVal__t425_top__DOT__ram__DOT__mem__v1 
            = vlSelfRef.t425_top__DOT__ram_wdata;
        __VdlyDim0__t425_top__DOT__ram__DOT__mem__v1 
            = (0x3ffU & (vlSelfRef.t425_top__DOT__ram_waddr 
                         >> 2U));
        __VdlySet__t425_top__DOT__ram__DOT__mem__v1 = 1U;
    }
    if (__VdlySet__t425_top__DOT__ram__DOT__mem__v0) {
        vlSelfRef.t425_top__DOT__ram__DOT__mem[__VdlyDim0__t425_top__DOT__ram__DOT__mem__v0] 
            = __VdlyVal__t425_top__DOT__ram__DOT__mem__v0;
    }
    if (__VdlySet__t425_top__DOT__ram__DOT__mem__v1) {
        vlSelfRef.t425_top__DOT__ram__DOT__mem[__VdlyDim0__t425_top__DOT__ram__DOT__mem__v1] 
            = __VdlyVal__t425_top__DOT__ram__DOT__mem__v1;
    }
    if (vlSelfRef.reset) {
        __Vdly__t425_top__DOT__core__DOT__state = 0U;
        __Vdly__t425_top__DOT__core__DOT__fetch_addr = 0x80000000U;
        __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0U;
        __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
        __Vdly__t425_top__DOT__core__DOT__areg = 0U;
        __Vdly__t425_top__DOT__core__DOT__breg = 0U;
        __Vdly__t425_top__DOT__core__DOT__creg = 0U;
        vlSelfRef.t425_top__DOT__core__DOT__oreg = 0U;
        __Vdly__t425_top__DOT__core__DOT__wptr = 0x80001000U;
        vlSelfRef.trace_valid = 0U;
        vlSelfRef.wr_valid = 0U;
        vlSelfRef.t425_top__DOT__ram_wr = 0U;
        __Vdly__t425_top__DOT__core__DOT__call_idx = 0U;
    } else {
        vlSelfRef.trace_valid = 0U;
        vlSelfRef.wr_valid = 0U;
        vlSelfRef.t425_top__DOT__ram_wr = 0U;
        if ((4U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__state))) {
            if ((2U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__state))) {
                __Vdly__t425_top__DOT__core__DOT__state = 5U;
            } else if ((1U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__state))) {
                __Vdly__t425_top__DOT__core__DOT__state = 5U;
            } else {
                __Vdly__t425_top__DOT__core__DOT__ibyte 
                    = (3U & ((IData)(1U) + (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte)));
                vlSelfRef.t425_top__DOT__core__DOT__oreg = 0U;
                __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                vlSelfRef.trace_valid = 1U;
                vlSelfRef.trace_pc = vlSelfRef.t425_top__DOT__core__DOT__insn_pc;
                vlSelfRef.trace_fn = vlSelfRef.t425_top__DOT__core__DOT__exe_fn;
                vlSelfRef.trace_op = vlSelfRef.t425_top__DOT__core__DOT__exe_op;
                vlSelfRef.trace_wptr = vlSelfRef.t425_top__DOT__core__DOT__wptr;
                if ((7U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__exe_fn))) {
                    __Vdly__t425_top__DOT__core__DOT__creg 
                        = vlSelfRef.t425_top__DOT__core__DOT__breg;
                    vlSelfRef.trace_a = vlSelfRef.t425_top__DOT__ram_rdata;
                    vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__breg;
                    __Vdly__t425_top__DOT__core__DOT__breg 
                        = vlSelfRef.t425_top__DOT__core__DOT__areg;
                    vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__areg;
                    __Vdly__t425_top__DOT__core__DOT__areg 
                        = vlSelfRef.t425_top__DOT__ram_rdata;
                } else {
                    __Vdly__t425_top__DOT__core__DOT__areg 
                        = vlSelfRef.t425_top__DOT__ram_rdata;
                    vlSelfRef.trace_a = vlSelfRef.t425_top__DOT__ram_rdata;
                    vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__breg;
                    vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__creg;
                }
                if ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte))) {
                    __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                        = ((IData)(4U) + vlSelfRef.t425_top__DOT__core__DOT__ibase);
                    __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0U;
                    __Vdly__t425_top__DOT__core__DOT__state = 0U;
                } else {
                    __Vdly__t425_top__DOT__core__DOT__state = 1U;
                }
            }
        } else if ((2U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__state))) {
            if ((1U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__state))) {
                if ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__call_idx))) {
                    __Vdly__t425_top__DOT__core__DOT__wptr 
                        = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                           - (IData)(0x10U));
                    __Vdly__t425_top__DOT__core__DOT__areg 
                        = vlSelfRef.t425_top__DOT__core__DOT__exe_next;
                    vlSelfRef.t425_top__DOT__core__DOT__oreg = 0U;
                    __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                    vlSelfRef.trace_valid = 1U;
                    vlSelfRef.trace_pc = vlSelfRef.t425_top__DOT__core__DOT__insn_pc;
                    vlSelfRef.trace_fn = vlSelfRef.t425_top__DOT__core__DOT__exe_fn;
                    vlSelfRef.trace_op = vlSelfRef.t425_top__DOT__core__DOT__exe_op;
                    vlSelfRef.trace_a = vlSelfRef.t425_top__DOT__core__DOT__exe_next;
                    vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__breg;
                    vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__creg;
                    vlSelfRef.trace_wptr = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                                            - (IData)(0x10U));
                    __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                        = (0xfffffffcU & vlSelfRef.t425_top__DOT__core__DOT__tgt_latch);
                    __Vdly__t425_top__DOT__core__DOT__fetch_ibyte 
                        = (3U & vlSelfRef.t425_top__DOT__core__DOT__tgt_latch);
                    __Vdly__t425_top__DOT__core__DOT__state = 0U;
                    __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                } else {
                    __Vdly__t425_top__DOT__core__DOT__call_idx 
                        = (3U & ((IData)(1U) + (IData)(vlSelfRef.t425_top__DOT__core__DOT__call_idx)));
                    vlSelfRef.wr_valid = 1U;
                    vlSelfRef.t425_top__DOT__ram_wr = 1U;
                    if ((0U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__call_idx))) {
                        vlSelfRef.t425_top__DOT__ram_waddr 
                            = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                               - (IData)(8U));
                        vlSelfRef.t425_top__DOT__ram_wdata 
                            = vlSelfRef.t425_top__DOT__core__DOT__breg;
                        vlSelfRef.wr_addr = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                                             - (IData)(8U));
                        vlSelfRef.wr_data = vlSelfRef.t425_top__DOT__core__DOT__breg;
                    } else if ((1U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__call_idx))) {
                        vlSelfRef.t425_top__DOT__ram_waddr 
                            = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                               - (IData)(0xcU));
                        vlSelfRef.t425_top__DOT__ram_wdata 
                            = vlSelfRef.t425_top__DOT__core__DOT__areg;
                        vlSelfRef.wr_addr = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                                             - (IData)(0xcU));
                        vlSelfRef.wr_data = vlSelfRef.t425_top__DOT__core__DOT__areg;
                    } else {
                        vlSelfRef.t425_top__DOT__ram_waddr 
                            = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                               - (IData)(0x10U));
                        vlSelfRef.t425_top__DOT__ram_wdata 
                            = vlSelfRef.t425_top__DOT__core__DOT__exe_next;
                        vlSelfRef.wr_data = vlSelfRef.t425_top__DOT__core__DOT__exe_next;
                        vlSelfRef.wr_addr = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                                             - (IData)(0x10U));
                    }
                }
            } else {
                __Vdly__t425_top__DOT__core__DOT__ibyte 
                    = (3U & ((IData)(1U) + (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte)));
                vlSelfRef.t425_top__DOT__core__DOT__oreg = 0U;
                __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                vlSelfRef.trace_valid = 1U;
                vlSelfRef.trace_pc = vlSelfRef.t425_top__DOT__core__DOT__insn_pc;
                vlSelfRef.trace_fn = vlSelfRef.t425_top__DOT__core__DOT__exe_fn;
                vlSelfRef.trace_op = vlSelfRef.t425_top__DOT__core__DOT__exe_op;
                vlSelfRef.trace_wptr = vlSelfRef.t425_top__DOT__core__DOT__wptr;
                if ((0xdU == (IData)(vlSelfRef.t425_top__DOT__core__DOT__exe_fn))) {
                    __Vdly__t425_top__DOT__core__DOT__areg 
                        = vlSelfRef.t425_top__DOT__core__DOT__breg;
                    vlSelfRef.trace_a = vlSelfRef.t425_top__DOT__core__DOT__breg;
                    __Vdly__t425_top__DOT__core__DOT__breg 
                        = vlSelfRef.t425_top__DOT__core__DOT__creg;
                    vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__creg;
                    vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__creg;
                } else {
                    __Vdly__t425_top__DOT__core__DOT__areg 
                        = vlSelfRef.t425_top__DOT__core__DOT__creg;
                    vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__breg;
                    vlSelfRef.trace_a = vlSelfRef.t425_top__DOT__core__DOT__creg;
                    vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__creg;
                }
                if ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte))) {
                    __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                        = ((IData)(4U) + vlSelfRef.t425_top__DOT__core__DOT__ibase);
                    __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0U;
                    __Vdly__t425_top__DOT__core__DOT__state = 0U;
                } else {
                    __Vdly__t425_top__DOT__core__DOT__state = 1U;
                }
            }
        } else if ((1U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__state))) {
            if (vlSelfRef.t425_top__DOT__core__DOT__insn_first) {
                __Vdly__t425_top__DOT__core__DOT__insn_pc 
                    = vlSelfRef.t425_top__DOT__core__DOT__pc_now;
                __Vdly__t425_top__DOT__core__DOT__insn_first = 0U;
            }
            vlSelfRef.t425_top__DOT__core__DOT__exe_next 
                = vlSelfRef.t425_top__DOT__core__DOT__next_now;
            if ((2U == (0xfU & ((IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte) 
                                >> 4U)))) {
                __Vdly__t425_top__DOT__core__DOT__ibyte 
                    = (3U & ((IData)(1U) + (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte)));
                vlSelfRef.t425_top__DOT__core__DOT__oreg 
                    = VL_SHIFTL_III(32,32,32, vlSelfRef.t425_top__DOT__core__DOT__op_now, 4U);
                if ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte))) {
                    __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                        = ((IData)(4U) + vlSelfRef.t425_top__DOT__core__DOT__ibase);
                    __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0U;
                    __Vdly__t425_top__DOT__core__DOT__state = 0U;
                }
            } else if ((6U == (0xfU & ((IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte) 
                                       >> 4U)))) {
                __Vdly__t425_top__DOT__core__DOT__ibyte 
                    = (3U & ((IData)(1U) + (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte)));
                vlSelfRef.t425_top__DOT__core__DOT__oreg 
                    = (~ (0xfU | VL_SHIFTL_III(32,32,32, vlSelfRef.t425_top__DOT__core__DOT__op_now, 4U)));
                if ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte))) {
                    __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                        = ((IData)(4U) + vlSelfRef.t425_top__DOT__core__DOT__ibase);
                    __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0U;
                    __Vdly__t425_top__DOT__core__DOT__state = 0U;
                }
            } else {
                vlSelfRef.t425_top__DOT__core__DOT__exe_fn 
                    = (0xfU & ((IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte) 
                               >> 4U));
                vlSelfRef.t425_top__DOT__core__DOT__exe_op 
                    = vlSelfRef.t425_top__DOT__core__DOT__op_now;
                if ((0x80U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                    if ((0x40U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                        if ((0x20U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                            if ((0x10U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                                __Vdly__t425_top__DOT__core__DOT__state = 5U;
                            } else if (([&]() {
                                        __Vfunc_t425_top__DOT__core__DOT__ram_ok__0__a 
                                            = vlSelfRef.t425_top__DOT__core__DOT__a_nonloc;
                                        __Vfunc_t425_top__DOT__core__DOT__ram_ok__0__Vfuncout 
                                            = (0x80000U 
                                               == (__Vfunc_t425_top__DOT__core__DOT__ram_ok__0__a 
                                                   >> 0xcU));
                                    }(), (IData)(__Vfunc_t425_top__DOT__core__DOT__ram_ok__0__Vfuncout))) {
                                vlSelfRef.t425_top__DOT__ram_wr = 1U;
                                vlSelfRef.wr_valid = 1U;
                                vlSelfRef.t425_top__DOT__ram_waddr 
                                    = vlSelfRef.t425_top__DOT__core__DOT__a_nonloc;
                                vlSelfRef.wr_addr = vlSelfRef.t425_top__DOT__core__DOT__a_nonloc;
                                vlSelfRef.t425_top__DOT__ram_wdata 
                                    = vlSelfRef.t425_top__DOT__core__DOT__breg;
                                __Vdly__t425_top__DOT__core__DOT__state = 2U;
                                vlSelfRef.wr_data = vlSelfRef.t425_top__DOT__core__DOT__breg;
                            } else {
                                __Vdly__t425_top__DOT__core__DOT__state = 5U;
                            }
                        } else if ((0x10U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                            if (([&]() {
                                        __Vfunc_t425_top__DOT__core__DOT__ram_ok__1__a 
                                            = vlSelfRef.t425_top__DOT__core__DOT__a_local;
                                        __Vfunc_t425_top__DOT__core__DOT__ram_ok__1__Vfuncout 
                                            = (0x80000U 
                                               == (__Vfunc_t425_top__DOT__core__DOT__ram_ok__1__a 
                                                   >> 0xcU));
                                    }(), (IData)(__Vfunc_t425_top__DOT__core__DOT__ram_ok__1__Vfuncout))) {
                                vlSelfRef.t425_top__DOT__ram_wr = 1U;
                                vlSelfRef.wr_valid = 1U;
                                vlSelfRef.t425_top__DOT__ram_waddr 
                                    = vlSelfRef.t425_top__DOT__core__DOT__a_local;
                                vlSelfRef.wr_addr = vlSelfRef.t425_top__DOT__core__DOT__a_local;
                                vlSelfRef.t425_top__DOT__ram_wdata 
                                    = vlSelfRef.t425_top__DOT__core__DOT__areg;
                                __Vdly__t425_top__DOT__core__DOT__state = 2U;
                                vlSelfRef.wr_data = vlSelfRef.t425_top__DOT__core__DOT__areg;
                            } else {
                                __Vdly__t425_top__DOT__core__DOT__state = 5U;
                            }
                        } else {
                            if ((vlSelfRef.t425_top__DOT__core__DOT__areg 
                                 == vlSelfRef.t425_top__DOT__core__DOT__op_now)) {
                                __Vdly__t425_top__DOT__core__DOT__areg = 1U;
                                vlSelfRef.trace_a = 1U;
                            } else {
                                __Vdly__t425_top__DOT__core__DOT__areg = 0U;
                                vlSelfRef.trace_a = 0U;
                            }
                            __Vdly__t425_top__DOT__core__DOT__ibyte 
                                = (3U & ((IData)(1U) 
                                         + (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte)));
                            vlSelfRef.t425_top__DOT__core__DOT__oreg = 0U;
                            vlSelfRef.trace_valid = 1U;
                            vlSelfRef.trace_pc = ((IData)(vlSelfRef.t425_top__DOT__core__DOT__insn_first)
                                                   ? vlSelfRef.t425_top__DOT__core__DOT__pc_now
                                                   : vlSelfRef.t425_top__DOT__core__DOT__insn_pc);
                            vlSelfRef.trace_fn = (0xfU 
                                                  & ((IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte) 
                                                     >> 4U));
                            vlSelfRef.trace_op = vlSelfRef.t425_top__DOT__core__DOT__op_now;
                            vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__breg;
                            vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__creg;
                            vlSelfRef.trace_wptr = vlSelfRef.t425_top__DOT__core__DOT__wptr;
                            if ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte))) {
                                __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                                    = ((IData)(4U) 
                                       + vlSelfRef.t425_top__DOT__core__DOT__ibase);
                                __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0U;
                                __Vdly__t425_top__DOT__core__DOT__state = 0U;
                            }
                            __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                        }
                    } else if ((0x20U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                        if ((0x10U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                            __Vdly__t425_top__DOT__core__DOT__wptr 
                                = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                                   + VL_SHIFTL_III(32,32,32, vlSelfRef.t425_top__DOT__core__DOT__op_now, 2U));
                            __Vdly__t425_top__DOT__core__DOT__ibyte 
                                = (3U & ((IData)(1U) 
                                         + (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte)));
                            vlSelfRef.t425_top__DOT__core__DOT__oreg = 0U;
                            vlSelfRef.trace_valid = 1U;
                            vlSelfRef.trace_pc = ((IData)(vlSelfRef.t425_top__DOT__core__DOT__insn_first)
                                                   ? vlSelfRef.t425_top__DOT__core__DOT__pc_now
                                                   : vlSelfRef.t425_top__DOT__core__DOT__insn_pc);
                            vlSelfRef.trace_fn = (0xfU 
                                                  & ((IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte) 
                                                     >> 4U));
                            vlSelfRef.trace_op = vlSelfRef.t425_top__DOT__core__DOT__op_now;
                            vlSelfRef.trace_a = vlSelfRef.t425_top__DOT__core__DOT__areg;
                            vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__breg;
                            vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__creg;
                            vlSelfRef.trace_wptr = 
                                (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                                 + VL_SHIFTL_III(32,32,32, vlSelfRef.t425_top__DOT__core__DOT__op_now, 2U));
                            if ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte))) {
                                __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                                    = ((IData)(4U) 
                                       + vlSelfRef.t425_top__DOT__core__DOT__ibase);
                                __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0U;
                                __Vdly__t425_top__DOT__core__DOT__state = 0U;
                            }
                            __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                        } else {
                            vlSelfRef.t425_top__DOT__core__DOT__oreg = 0U;
                            vlSelfRef.trace_valid = 1U;
                            vlSelfRef.trace_pc = ((IData)(vlSelfRef.t425_top__DOT__core__DOT__insn_first)
                                                   ? vlSelfRef.t425_top__DOT__core__DOT__pc_now
                                                   : vlSelfRef.t425_top__DOT__core__DOT__insn_pc);
                            vlSelfRef.trace_fn = (0xfU 
                                                  & ((IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte) 
                                                     >> 4U));
                            vlSelfRef.trace_op = vlSelfRef.t425_top__DOT__core__DOT__op_now;
                            vlSelfRef.trace_wptr = vlSelfRef.t425_top__DOT__core__DOT__wptr;
                            __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                            __Vdly__t425_top__DOT__core__DOT__ibyte 
                                = (3U & ((IData)(1U) 
                                         + (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte)));
                            if ((0U == vlSelfRef.t425_top__DOT__core__DOT__areg)) {
                                vlSelfRef.trace_a = vlSelfRef.t425_top__DOT__core__DOT__areg;
                                vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__breg;
                                vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__creg;
                                __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                                    = (0xfffffffcU 
                                       & vlSelfRef.t425_top__DOT__core__DOT__tgt_now);
                                __Vdly__t425_top__DOT__core__DOT__fetch_ibyte 
                                    = (3U & vlSelfRef.t425_top__DOT__core__DOT__tgt_now);
                                __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                                __Vdly__t425_top__DOT__core__DOT__state = 0U;
                            } else {
                                __Vdly__t425_top__DOT__core__DOT__areg 
                                    = vlSelfRef.t425_top__DOT__core__DOT__breg;
                                __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                                if ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte))) {
                                    __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                                        = ((IData)(4U) 
                                           + vlSelfRef.t425_top__DOT__core__DOT__ibase);
                                    __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0U;
                                    __Vdly__t425_top__DOT__core__DOT__state = 0U;
                                }
                                vlSelfRef.trace_a = vlSelfRef.t425_top__DOT__core__DOT__breg;
                                __Vdly__t425_top__DOT__core__DOT__breg 
                                    = vlSelfRef.t425_top__DOT__core__DOT__creg;
                                vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__creg;
                                vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__creg;
                            }
                        }
                    } else if ((0x10U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                        if (([&]() {
                                    __Vfunc_t425_top__DOT__core__DOT__ram_ok__2__a 
                                        = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                                           - (IData)(4U));
                                    __Vfunc_t425_top__DOT__core__DOT__ram_ok__2__Vfuncout 
                                        = (0x80000U 
                                           == (__Vfunc_t425_top__DOT__core__DOT__ram_ok__2__a 
                                               >> 0xcU));
                                }(), (IData)(__Vfunc_t425_top__DOT__core__DOT__ram_ok__2__Vfuncout))) {
                            vlSelfRef.t425_top__DOT__ram_wr = 1U;
                            vlSelfRef.wr_valid = 1U;
                            vlSelfRef.t425_top__DOT__ram_waddr 
                                = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                                   - (IData)(4U));
                            vlSelfRef.t425_top__DOT__ram_wdata 
                                = vlSelfRef.t425_top__DOT__core__DOT__creg;
                            __Vdly__t425_top__DOT__core__DOT__call_idx = 0U;
                            __Vdly__t425_top__DOT__core__DOT__state = 3U;
                            vlSelfRef.wr_addr = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                                                 - (IData)(4U));
                            vlSelfRef.wr_data = vlSelfRef.t425_top__DOT__core__DOT__creg;
                        } else {
                            __Vdly__t425_top__DOT__core__DOT__state = 5U;
                        }
                    } else {
                        __Vdly__t425_top__DOT__core__DOT__ibyte 
                            = (3U & ((IData)(1U) + (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte)));
                        __Vdly__t425_top__DOT__core__DOT__areg 
                            = (IData)(vlSelfRef.t425_top__DOT__core__DOT__adc_sum);
                        vlSelfRef.t425_top__DOT__core__DOT__oreg = 0U;
                        vlSelfRef.trace_valid = 1U;
                        vlSelfRef.trace_pc = ((IData)(vlSelfRef.t425_top__DOT__core__DOT__insn_first)
                                               ? vlSelfRef.t425_top__DOT__core__DOT__pc_now
                                               : vlSelfRef.t425_top__DOT__core__DOT__insn_pc);
                        vlSelfRef.trace_fn = (0xfU 
                                              & ((IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte) 
                                                 >> 4U));
                        vlSelfRef.trace_op = vlSelfRef.t425_top__DOT__core__DOT__op_now;
                        vlSelfRef.trace_a = (IData)(vlSelfRef.t425_top__DOT__core__DOT__adc_sum);
                        vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__breg;
                        vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__creg;
                        vlSelfRef.trace_wptr = vlSelfRef.t425_top__DOT__core__DOT__wptr;
                        if ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte))) {
                            __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                                = ((IData)(4U) + vlSelfRef.t425_top__DOT__core__DOT__ibase);
                            __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0U;
                            __Vdly__t425_top__DOT__core__DOT__state = 0U;
                        }
                        __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                    }
                } else if ((0x40U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                    if ((0x20U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                        if ((0x10U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                            if (([&]() {
                                        __Vfunc_t425_top__DOT__core__DOT__ram_ok__3__a 
                                            = vlSelfRef.t425_top__DOT__core__DOT__a_local;
                                        __Vfunc_t425_top__DOT__core__DOT__ram_ok__3__Vfuncout 
                                            = (0x80000U 
                                               == (__Vfunc_t425_top__DOT__core__DOT__ram_ok__3__a 
                                                   >> 0xcU));
                                    }(), (IData)(__Vfunc_t425_top__DOT__core__DOT__ram_ok__3__Vfuncout))) {
                                vlSelfRef.t425_top__DOT__core__DOT__rd_addr 
                                    = vlSelfRef.t425_top__DOT__core__DOT__a_local;
                                __Vdly__t425_top__DOT__core__DOT__state = 4U;
                            } else {
                                __Vdly__t425_top__DOT__core__DOT__state = 5U;
                            }
                        } else {
                            __Vdly__t425_top__DOT__core__DOT__state = 5U;
                        }
                    } else if ((0x10U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                        __Vdly__t425_top__DOT__core__DOT__areg 
                            = (vlSelfRef.t425_top__DOT__core__DOT__areg 
                               + VL_SHIFTL_III(32,32,32, vlSelfRef.t425_top__DOT__core__DOT__op_now, 2U));
                        __Vdly__t425_top__DOT__core__DOT__ibyte 
                            = (3U & ((IData)(1U) + (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte)));
                        vlSelfRef.t425_top__DOT__core__DOT__oreg = 0U;
                        vlSelfRef.trace_valid = 1U;
                        vlSelfRef.trace_pc = ((IData)(vlSelfRef.t425_top__DOT__core__DOT__insn_first)
                                               ? vlSelfRef.t425_top__DOT__core__DOT__pc_now
                                               : vlSelfRef.t425_top__DOT__core__DOT__insn_pc);
                        vlSelfRef.trace_fn = (0xfU 
                                              & ((IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte) 
                                                 >> 4U));
                        vlSelfRef.trace_op = vlSelfRef.t425_top__DOT__core__DOT__op_now;
                        vlSelfRef.trace_a = (vlSelfRef.t425_top__DOT__core__DOT__areg 
                                             + VL_SHIFTL_III(32,32,32, vlSelfRef.t425_top__DOT__core__DOT__op_now, 2U));
                        vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__breg;
                        vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__creg;
                        vlSelfRef.trace_wptr = vlSelfRef.t425_top__DOT__core__DOT__wptr;
                        if ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte))) {
                            __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                                = ((IData)(4U) + vlSelfRef.t425_top__DOT__core__DOT__ibase);
                            __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0U;
                            __Vdly__t425_top__DOT__core__DOT__state = 0U;
                        }
                        __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                    } else {
                        __Vdly__t425_top__DOT__core__DOT__ibyte 
                            = (3U & ((IData)(1U) + (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte)));
                        __Vdly__t425_top__DOT__core__DOT__creg 
                            = vlSelfRef.t425_top__DOT__core__DOT__breg;
                        vlSelfRef.t425_top__DOT__core__DOT__oreg = 0U;
                        vlSelfRef.trace_valid = 1U;
                        vlSelfRef.trace_pc = ((IData)(vlSelfRef.t425_top__DOT__core__DOT__insn_first)
                                               ? vlSelfRef.t425_top__DOT__core__DOT__pc_now
                                               : vlSelfRef.t425_top__DOT__core__DOT__insn_pc);
                        vlSelfRef.trace_fn = (0xfU 
                                              & ((IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte) 
                                                 >> 4U));
                        vlSelfRef.trace_op = vlSelfRef.t425_top__DOT__core__DOT__op_now;
                        vlSelfRef.trace_a = vlSelfRef.t425_top__DOT__core__DOT__op_now;
                        vlSelfRef.trace_wptr = vlSelfRef.t425_top__DOT__core__DOT__wptr;
                        if ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte))) {
                            __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                                = ((IData)(4U) + vlSelfRef.t425_top__DOT__core__DOT__ibase);
                            __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0U;
                            __Vdly__t425_top__DOT__core__DOT__state = 0U;
                        }
                        vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__breg;
                        __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                        __Vdly__t425_top__DOT__core__DOT__breg 
                            = vlSelfRef.t425_top__DOT__core__DOT__areg;
                        vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__areg;
                        __Vdly__t425_top__DOT__core__DOT__areg 
                            = vlSelfRef.t425_top__DOT__core__DOT__op_now;
                    }
                } else if ((0x20U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                    if ((0x10U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                        if (([&]() {
                                    __Vfunc_t425_top__DOT__core__DOT__ram_ok__4__a 
                                        = vlSelfRef.t425_top__DOT__core__DOT__a_nonloc;
                                    __Vfunc_t425_top__DOT__core__DOT__ram_ok__4__Vfuncout 
                                        = (0x80000U 
                                           == (__Vfunc_t425_top__DOT__core__DOT__ram_ok__4__a 
                                               >> 0xcU));
                                }(), (IData)(__Vfunc_t425_top__DOT__core__DOT__ram_ok__4__Vfuncout))) {
                            vlSelfRef.t425_top__DOT__core__DOT__rd_addr 
                                = vlSelfRef.t425_top__DOT__core__DOT__a_nonloc;
                            __Vdly__t425_top__DOT__core__DOT__state = 4U;
                        } else {
                            __Vdly__t425_top__DOT__core__DOT__state = 5U;
                        }
                    } else {
                        __Vdly__t425_top__DOT__core__DOT__state = 5U;
                    }
                } else if ((0x10U & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))) {
                    __Vdly__t425_top__DOT__core__DOT__ibyte 
                        = (3U & ((IData)(1U) + (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte)));
                    __Vdly__t425_top__DOT__core__DOT__creg 
                        = vlSelfRef.t425_top__DOT__core__DOT__breg;
                    vlSelfRef.t425_top__DOT__core__DOT__oreg = 0U;
                    vlSelfRef.trace_valid = 1U;
                    vlSelfRef.trace_pc = ((IData)(vlSelfRef.t425_top__DOT__core__DOT__insn_first)
                                           ? vlSelfRef.t425_top__DOT__core__DOT__pc_now
                                           : vlSelfRef.t425_top__DOT__core__DOT__insn_pc);
                    vlSelfRef.trace_fn = (0xfU & ((IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte) 
                                                  >> 4U));
                    vlSelfRef.trace_op = vlSelfRef.t425_top__DOT__core__DOT__op_now;
                    vlSelfRef.trace_a = vlSelfRef.t425_top__DOT__core__DOT__a_local;
                    vlSelfRef.trace_wptr = vlSelfRef.t425_top__DOT__core__DOT__wptr;
                    if ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte))) {
                        __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                            = ((IData)(4U) + vlSelfRef.t425_top__DOT__core__DOT__ibase);
                        __Vdly__t425_top__DOT__core__DOT__fetch_ibyte = 0U;
                        __Vdly__t425_top__DOT__core__DOT__state = 0U;
                    }
                    vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__breg;
                    __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                    __Vdly__t425_top__DOT__core__DOT__breg 
                        = vlSelfRef.t425_top__DOT__core__DOT__areg;
                    vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__areg;
                    __Vdly__t425_top__DOT__core__DOT__areg 
                        = vlSelfRef.t425_top__DOT__core__DOT__a_local;
                } else {
                    vlSelfRef.trace_valid = 1U;
                    vlSelfRef.trace_pc = ((IData)(vlSelfRef.t425_top__DOT__core__DOT__insn_first)
                                           ? vlSelfRef.t425_top__DOT__core__DOT__pc_now
                                           : vlSelfRef.t425_top__DOT__core__DOT__insn_pc);
                    vlSelfRef.trace_fn = (0xfU & ((IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte) 
                                                  >> 4U));
                    vlSelfRef.trace_op = vlSelfRef.t425_top__DOT__core__DOT__op_now;
                    vlSelfRef.trace_a = vlSelfRef.t425_top__DOT__core__DOT__areg;
                    vlSelfRef.trace_b = vlSelfRef.t425_top__DOT__core__DOT__breg;
                    vlSelfRef.trace_c = vlSelfRef.t425_top__DOT__core__DOT__creg;
                    vlSelfRef.trace_wptr = vlSelfRef.t425_top__DOT__core__DOT__wptr;
                    vlSelfRef.t425_top__DOT__core__DOT__oreg = 0U;
                    __Vdly__t425_top__DOT__core__DOT__fetch_addr 
                        = (0xfffffffcU & vlSelfRef.t425_top__DOT__core__DOT__tgt_now);
                    __Vdly__t425_top__DOT__core__DOT__fetch_ibyte 
                        = (3U & vlSelfRef.t425_top__DOT__core__DOT__tgt_now);
                    __Vdly__t425_top__DOT__core__DOT__state = 0U;
                    __Vdly__t425_top__DOT__core__DOT__insn_first = 1U;
                }
            }
        } else {
            vlSelfRef.t425_top__DOT__core__DOT__ireg 
                = vlSelfRef.t425_top__DOT__ram_rdata;
            vlSelfRef.t425_top__DOT__core__DOT__ibase 
                = vlSelfRef.t425_top__DOT__core__DOT__fetch_addr;
            __Vdly__t425_top__DOT__core__DOT__ibyte 
                = vlSelfRef.t425_top__DOT__core__DOT__fetch_ibyte;
            __Vdly__t425_top__DOT__core__DOT__state = 1U;
        }
    }
    vlSelfRef.t425_top__DOT__core__DOT__fetch_ibyte 
        = __Vdly__t425_top__DOT__core__DOT__fetch_ibyte;
    vlSelfRef.t425_top__DOT__core__DOT__insn_first 
        = __Vdly__t425_top__DOT__core__DOT__insn_first;
    vlSelfRef.t425_top__DOT__core__DOT__breg = __Vdly__t425_top__DOT__core__DOT__breg;
    vlSelfRef.t425_top__DOT__core__DOT__creg = __Vdly__t425_top__DOT__core__DOT__creg;
    vlSelfRef.t425_top__DOT__core__DOT__call_idx = __Vdly__t425_top__DOT__core__DOT__call_idx;
    vlSelfRef.t425_top__DOT__core__DOT__insn_pc = __Vdly__t425_top__DOT__core__DOT__insn_pc;
    vlSelfRef.t425_top__DOT__core__DOT__wptr = __Vdly__t425_top__DOT__core__DOT__wptr;
    vlSelfRef.t425_top__DOT__core__DOT__fetch_addr 
        = __Vdly__t425_top__DOT__core__DOT__fetch_addr;
    vlSelfRef.t425_top__DOT__core__DOT__areg = __Vdly__t425_top__DOT__core__DOT__areg;
    vlSelfRef.t425_top__DOT__core__DOT__state = __Vdly__t425_top__DOT__core__DOT__state;
    vlSelfRef.t425_top__DOT__core__DOT__ibyte = __Vdly__t425_top__DOT__core__DOT__ibyte;
    vlSelfRef.t425_top__DOT__core__DOT__tgt_latch = 
        (vlSelfRef.t425_top__DOT__core__DOT__exe_next 
         + vlSelfRef.t425_top__DOT__core__DOT__exe_op);
    vlSelfRef.error = (5U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__state));
    vlSelfRef.t425_top__DOT__ram_rdata = vlSelfRef.t425_top__DOT__ram__DOT__mem
        [(0x3ffU & (((4U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__state))
                      ? vlSelfRef.t425_top__DOT__core__DOT__rd_addr
                      : vlSelfRef.t425_top__DOT__core__DOT__fetch_addr) 
                    >> 2U))];
    vlSelfRef.t425_top__DOT__core__DOT__pc_now = (vlSelfRef.t425_top__DOT__core__DOT__ibase 
                                                  + (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte));
    vlSelfRef.t425_top__DOT__core__DOT__dbyte = (0xffU 
                                                 & (vlSelfRef.t425_top__DOT__core__DOT__ireg 
                                                    >> 
                                                    (0x1fU 
                                                     & VL_SHIFTL_III(5,5,32, (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte), 3U))));
    vlSelfRef.t425_top__DOT__core__DOT__next_now = 
        ((3U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__ibyte))
          ? ((IData)(4U) + vlSelfRef.t425_top__DOT__core__DOT__ibase)
          : ((IData)(1U) + vlSelfRef.t425_top__DOT__core__DOT__pc_now));
    vlSelfRef.t425_top__DOT__core__DOT__op_now = (vlSelfRef.t425_top__DOT__core__DOT__oreg 
                                                  | (0xfU 
                                                     & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte)));
    vlSelfRef.t425_top__DOT__core__DOT__tgt_now = (vlSelfRef.t425_top__DOT__core__DOT__next_now 
                                                   + vlSelfRef.t425_top__DOT__core__DOT__op_now);
    vlSelfRef.t425_top__DOT__core__DOT__a_local = (vlSelfRef.t425_top__DOT__core__DOT__wptr 
                                                   + 
                                                   VL_SHIFTL_III(32,32,32, vlSelfRef.t425_top__DOT__core__DOT__op_now, 2U));
    vlSelfRef.t425_top__DOT__core__DOT__adc_sum = (0x1ffffffffULL 
                                                   & ((((QData)((IData)(
                                                                        (vlSelfRef.t425_top__DOT__core__DOT__areg 
                                                                         >> 0x1fU))) 
                                                        << 0x20U) 
                                                       | (QData)((IData)(vlSelfRef.t425_top__DOT__core__DOT__areg))) 
                                                      + 
                                                      (((QData)((IData)(
                                                                        (vlSelfRef.t425_top__DOT__core__DOT__op_now 
                                                                         >> 0x1fU))) 
                                                        << 0x20U) 
                                                       | (QData)((IData)(vlSelfRef.t425_top__DOT__core__DOT__op_now)))));
    vlSelfRef.t425_top__DOT__core__DOT__a_nonloc = 
        (vlSelfRef.t425_top__DOT__core__DOT__areg + 
         VL_SHIFTL_III(32,32,32, vlSelfRef.t425_top__DOT__core__DOT__op_now, 2U));
}

void Vt425_top___024root___eval_triggers__act(Vt425_top___024root* vlSelf);

bool Vt425_top___024root___eval_phase__act(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval_phase__act\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Init
    VlTriggerVec<1> __VpreTriggered;
    CData/*0:0*/ __VactExecute;
    // Body
    Vt425_top___024root___eval_triggers__act(vlSelf);
    __VactExecute = vlSelfRef.__VactTriggered.any();
    if (__VactExecute) {
        __VpreTriggered.andNot(vlSelfRef.__VactTriggered, vlSelfRef.__VnbaTriggered);
        vlSelfRef.__VnbaTriggered.thisOr(vlSelfRef.__VactTriggered);
        Vt425_top___024root___eval_act(vlSelf);
    }
    return (__VactExecute);
}

bool Vt425_top___024root___eval_phase__nba(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval_phase__nba\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Init
    CData/*0:0*/ __VnbaExecute;
    // Body
    __VnbaExecute = vlSelfRef.__VnbaTriggered.any();
    if (__VnbaExecute) {
        Vt425_top___024root___eval_nba(vlSelf);
        vlSelfRef.__VnbaTriggered.clear();
    }
    return (__VnbaExecute);
}

#ifdef VL_DEBUG
VL_ATTR_COLD void Vt425_top___024root___dump_triggers__nba(Vt425_top___024root* vlSelf);
#endif  // VL_DEBUG
#ifdef VL_DEBUG
VL_ATTR_COLD void Vt425_top___024root___dump_triggers__act(Vt425_top___024root* vlSelf);
#endif  // VL_DEBUG

void Vt425_top___024root___eval(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Init
    IData/*31:0*/ __VnbaIterCount;
    CData/*0:0*/ __VnbaContinue;
    // Body
    __VnbaIterCount = 0U;
    __VnbaContinue = 1U;
    while (__VnbaContinue) {
        if (VL_UNLIKELY((0x64U < __VnbaIterCount))) {
#ifdef VL_DEBUG
            Vt425_top___024root___dump_triggers__nba(vlSelf);
#endif
            VL_FATAL_MT("/home/philpem/transputer/rtl/t425/t425_top.v", 9, "", "NBA region did not converge.");
        }
        __VnbaIterCount = ((IData)(1U) + __VnbaIterCount);
        __VnbaContinue = 0U;
        vlSelfRef.__VactIterCount = 0U;
        vlSelfRef.__VactContinue = 1U;
        while (vlSelfRef.__VactContinue) {
            if (VL_UNLIKELY((0x64U < vlSelfRef.__VactIterCount))) {
#ifdef VL_DEBUG
                Vt425_top___024root___dump_triggers__act(vlSelf);
#endif
                VL_FATAL_MT("/home/philpem/transputer/rtl/t425/t425_top.v", 9, "", "Active region did not converge.");
            }
            vlSelfRef.__VactIterCount = ((IData)(1U) 
                                         + vlSelfRef.__VactIterCount);
            vlSelfRef.__VactContinue = 0U;
            if (Vt425_top___024root___eval_phase__act(vlSelf)) {
                vlSelfRef.__VactContinue = 1U;
            }
        }
        if (Vt425_top___024root___eval_phase__nba(vlSelf)) {
            __VnbaContinue = 1U;
        }
    }
}

#ifdef VL_DEBUG
void Vt425_top___024root___eval_debug_assertions(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval_debug_assertions\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if (VL_UNLIKELY((vlSelfRef.clk & 0xfeU))) {
        Verilated::overWidthError("clk");}
    if (VL_UNLIKELY((vlSelfRef.reset & 0xfeU))) {
        Verilated::overWidthError("reset");}
    if (VL_UNLIKELY((vlSelfRef.load_en & 0xfeU))) {
        Verilated::overWidthError("load_en");}
    if (VL_UNLIKELY((vlSelfRef.load_widx & 0xfc00U))) {
        Verilated::overWidthError("load_widx");}
}
#endif  // VL_DEBUG
