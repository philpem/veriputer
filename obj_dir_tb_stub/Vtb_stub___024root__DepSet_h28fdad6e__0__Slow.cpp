// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See Vtb_stub.h for the primary calling header

#include "Vtb_stub__pch.h"
#include "Vtb_stub___024root.h"

VL_ATTR_COLD void Vtb_stub___024root___eval_static(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___eval_static\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

VL_ATTR_COLD void Vtb_stub___024root___eval_initial(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___eval_initial\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelfRef.__Vtrigprevexpr___TOP__clk__0 = vlSelfRef.clk;
}

VL_ATTR_COLD void Vtb_stub___024root___eval_final(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___eval_final\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

VL_ATTR_COLD void Vtb_stub___024root___eval_settle(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___eval_settle\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_stub___024root___dump_triggers__act(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___dump_triggers__act\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if ((1U & (~ vlSelfRef.__VactTriggered.any()))) {
        VL_DBG_MSGF("         No triggers active\n");
    }
    if ((1ULL & vlSelfRef.__VactTriggered.word(0U))) {
        VL_DBG_MSGF("         'act' region trigger index 0 is active: @(posedge clk)\n");
    }
}
#endif  // VL_DEBUG

#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_stub___024root___dump_triggers__nba(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___dump_triggers__nba\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if ((1U & (~ vlSelfRef.__VnbaTriggered.any()))) {
        VL_DBG_MSGF("         No triggers active\n");
    }
    if ((1ULL & vlSelfRef.__VnbaTriggered.word(0U))) {
        VL_DBG_MSGF("         'nba' region trigger index 0 is active: @(posedge clk)\n");
    }
}
#endif  // VL_DEBUG

VL_ATTR_COLD void Vtb_stub___024root___ctor_var_reset(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___ctor_var_reset\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelf->clk = VL_RAND_RESET_I(1);
    vlSelf->reset = VL_RAND_RESET_I(1);
    vlSelf->mem_addr = VL_RAND_RESET_I(32);
    vlSelf->mem_wdata = VL_RAND_RESET_I(32);
    vlSelf->mem_rdata = VL_RAND_RESET_I(32);
    vlSelf->mem_wr = VL_RAND_RESET_I(1);
    vlSelf->trace_valid = VL_RAND_RESET_I(1);
    vlSelf->trace_pc = VL_RAND_RESET_I(32);
    vlSelf->trace_fn = VL_RAND_RESET_I(4);
    vlSelf->trace_op = VL_RAND_RESET_I(32);
    vlSelf->trace_a = VL_RAND_RESET_I(32);
    vlSelf->trace_b = VL_RAND_RESET_I(32);
    vlSelf->trace_c = VL_RAND_RESET_I(32);
    vlSelf->trace_wptr = VL_RAND_RESET_I(32);
    vlSelf->done = VL_RAND_RESET_I(1);
    vlSelf->tb_stub__DOT__state = VL_RAND_RESET_I(3);
    vlSelf->__Vtrigprevexpr___TOP__clk__0 = VL_RAND_RESET_I(1);
}
