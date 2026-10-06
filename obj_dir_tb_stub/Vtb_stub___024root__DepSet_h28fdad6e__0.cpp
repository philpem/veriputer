// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See Vtb_stub.h for the primary calling header

#include "Vtb_stub__pch.h"
#include "Vtb_stub___024root.h"

void Vtb_stub___024root___eval_act(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___eval_act\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

void Vtb_stub___024root___nba_sequent__TOP__0(Vtb_stub___024root* vlSelf);

void Vtb_stub___024root___eval_nba(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___eval_nba\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if ((1ULL & vlSelfRef.__VnbaTriggered.word(0U))) {
        Vtb_stub___024root___nba_sequent__TOP__0(vlSelf);
    }
}

VL_INLINE_OPT void Vtb_stub___024root___nba_sequent__TOP__0(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___nba_sequent__TOP__0\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Init
    CData/*2:0*/ __Vdly__tb_stub__DOT__state;
    __Vdly__tb_stub__DOT__state = 0;
    // Body
    __Vdly__tb_stub__DOT__state = vlSelfRef.tb_stub__DOT__state;
    if (vlSelfRef.reset) {
        vlSelfRef.trace_b = 0U;
        vlSelfRef.trace_c = 0U;
        vlSelfRef.trace_wptr = 0U;
        __Vdly__tb_stub__DOT__state = 0U;
        vlSelfRef.mem_addr = 0U;
        vlSelfRef.mem_wdata = 0U;
        vlSelfRef.mem_wr = 0U;
        vlSelfRef.trace_valid = 0U;
        vlSelfRef.trace_pc = 0U;
        vlSelfRef.trace_fn = 0U;
        vlSelfRef.trace_op = 0U;
        vlSelfRef.trace_a = 0U;
        vlSelfRef.done = 0U;
    } else {
        vlSelfRef.mem_wr = 0U;
        vlSelfRef.trace_valid = 0U;
        if ((4U & (IData)(vlSelfRef.tb_stub__DOT__state))) {
            if ((2U & (IData)(vlSelfRef.tb_stub__DOT__state))) {
                __Vdly__tb_stub__DOT__state = 6U;
            } else if ((1U & (IData)(vlSelfRef.tb_stub__DOT__state))) {
                vlSelfRef.trace_valid = 1U;
                vlSelfRef.trace_pc = 5U;
                vlSelfRef.trace_fn = 0U;
                vlSelfRef.trace_op = 0U;
                vlSelfRef.trace_a = 0U;
                vlSelfRef.done = 1U;
                __Vdly__tb_stub__DOT__state = 6U;
            } else {
                vlSelfRef.mem_addr = 0x108U;
                vlSelfRef.mem_wdata = 0x33333333U;
                vlSelfRef.mem_wr = 1U;
                vlSelfRef.trace_valid = 1U;
                vlSelfRef.trace_pc = 4U;
                vlSelfRef.trace_fn = 1U;
                vlSelfRef.trace_op = 0x108U;
                vlSelfRef.trace_a = 0x33333333U;
                __Vdly__tb_stub__DOT__state = 5U;
            }
        } else if ((2U & (IData)(vlSelfRef.tb_stub__DOT__state))) {
            if ((1U & (IData)(vlSelfRef.tb_stub__DOT__state))) {
                vlSelfRef.trace_valid = 1U;
                vlSelfRef.trace_pc = 3U;
                vlSelfRef.trace_fn = 2U;
                vlSelfRef.trace_op = 0x104U;
                vlSelfRef.trace_a = vlSelfRef.mem_rdata;
                __Vdly__tb_stub__DOT__state = 4U;
            } else {
                vlSelfRef.mem_addr = 0x104U;
                vlSelfRef.mem_wdata = 0x22222222U;
                vlSelfRef.mem_wr = 1U;
                vlSelfRef.trace_valid = 1U;
                vlSelfRef.trace_pc = 2U;
                vlSelfRef.trace_fn = 1U;
                vlSelfRef.trace_op = 0x104U;
                vlSelfRef.trace_a = 0x22222222U;
                __Vdly__tb_stub__DOT__state = 3U;
            }
        } else if ((1U & (IData)(vlSelfRef.tb_stub__DOT__state))) {
            vlSelfRef.mem_addr = 0x100U;
            vlSelfRef.mem_wdata = 0x11111111U;
            vlSelfRef.mem_wr = 1U;
            vlSelfRef.trace_valid = 1U;
            vlSelfRef.trace_pc = 1U;
            vlSelfRef.trace_fn = 1U;
            vlSelfRef.trace_op = 0x100U;
            vlSelfRef.trace_a = 0x11111111U;
            __Vdly__tb_stub__DOT__state = 2U;
        } else {
            __Vdly__tb_stub__DOT__state = 1U;
        }
    }
    vlSelfRef.tb_stub__DOT__state = __Vdly__tb_stub__DOT__state;
}

void Vtb_stub___024root___eval_triggers__act(Vtb_stub___024root* vlSelf);

bool Vtb_stub___024root___eval_phase__act(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___eval_phase__act\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Init
    VlTriggerVec<1> __VpreTriggered;
    CData/*0:0*/ __VactExecute;
    // Body
    Vtb_stub___024root___eval_triggers__act(vlSelf);
    __VactExecute = vlSelfRef.__VactTriggered.any();
    if (__VactExecute) {
        __VpreTriggered.andNot(vlSelfRef.__VactTriggered, vlSelfRef.__VnbaTriggered);
        vlSelfRef.__VnbaTriggered.thisOr(vlSelfRef.__VactTriggered);
        Vtb_stub___024root___eval_act(vlSelf);
    }
    return (__VactExecute);
}

bool Vtb_stub___024root___eval_phase__nba(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___eval_phase__nba\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Init
    CData/*0:0*/ __VnbaExecute;
    // Body
    __VnbaExecute = vlSelfRef.__VnbaTriggered.any();
    if (__VnbaExecute) {
        Vtb_stub___024root___eval_nba(vlSelf);
        vlSelfRef.__VnbaTriggered.clear();
    }
    return (__VnbaExecute);
}

#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_stub___024root___dump_triggers__nba(Vtb_stub___024root* vlSelf);
#endif  // VL_DEBUG
#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_stub___024root___dump_triggers__act(Vtb_stub___024root* vlSelf);
#endif  // VL_DEBUG

void Vtb_stub___024root___eval(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___eval\n"); );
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
            Vtb_stub___024root___dump_triggers__nba(vlSelf);
#endif
            VL_FATAL_MT("/home/philpem/transputer/rtl/tb_stub.v", 18, "", "NBA region did not converge.");
        }
        __VnbaIterCount = ((IData)(1U) + __VnbaIterCount);
        __VnbaContinue = 0U;
        vlSelfRef.__VactIterCount = 0U;
        vlSelfRef.__VactContinue = 1U;
        while (vlSelfRef.__VactContinue) {
            if (VL_UNLIKELY((0x64U < vlSelfRef.__VactIterCount))) {
#ifdef VL_DEBUG
                Vtb_stub___024root___dump_triggers__act(vlSelf);
#endif
                VL_FATAL_MT("/home/philpem/transputer/rtl/tb_stub.v", 18, "", "Active region did not converge.");
            }
            vlSelfRef.__VactIterCount = ((IData)(1U) 
                                         + vlSelfRef.__VactIterCount);
            vlSelfRef.__VactContinue = 0U;
            if (Vtb_stub___024root___eval_phase__act(vlSelf)) {
                vlSelfRef.__VactContinue = 1U;
            }
        }
        if (Vtb_stub___024root___eval_phase__nba(vlSelf)) {
            __VnbaContinue = 1U;
        }
    }
}

#ifdef VL_DEBUG
void Vtb_stub___024root___eval_debug_assertions(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___eval_debug_assertions\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if (VL_UNLIKELY((vlSelfRef.clk & 0xfeU))) {
        Verilated::overWidthError("clk");}
    if (VL_UNLIKELY((vlSelfRef.reset & 0xfeU))) {
        Verilated::overWidthError("reset");}
}
#endif  // VL_DEBUG
