// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See Vt425_top.h for the primary calling header

#include "Vt425_top__pch.h"
#include "Vt425_top___024root.h"

VL_ATTR_COLD void Vt425_top___024root___eval_static(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval_static\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

VL_ATTR_COLD void Vt425_top___024root___eval_initial__TOP(Vt425_top___024root* vlSelf);

VL_ATTR_COLD void Vt425_top___024root___eval_initial(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval_initial\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    Vt425_top___024root___eval_initial__TOP(vlSelf);
    vlSelfRef.__Vtrigprevexpr___TOP__clk__0 = vlSelfRef.clk;
}

VL_ATTR_COLD void Vt425_top___024root___eval_initial__TOP(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval_initial__TOP\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Init
    IData/*31:0*/ t425_top__DOT__ram__DOT__i;
    t425_top__DOT__ram__DOT__i = 0;
    // Body
    t425_top__DOT__ram__DOT__i = 0U;
    while (VL_GTS_III(32, 0x400U, t425_top__DOT__ram__DOT__i)) {
        vlSelfRef.t425_top__DOT__ram__DOT__mem[(0x3ffU 
                                                & t425_top__DOT__ram__DOT__i)] = 0U;
        t425_top__DOT__ram__DOT__i = ((IData)(1U) + t425_top__DOT__ram__DOT__i);
    }
}

VL_ATTR_COLD void Vt425_top___024root___eval_final(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval_final\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
}

#ifdef VL_DEBUG
VL_ATTR_COLD void Vt425_top___024root___dump_triggers__stl(Vt425_top___024root* vlSelf);
#endif  // VL_DEBUG
VL_ATTR_COLD bool Vt425_top___024root___eval_phase__stl(Vt425_top___024root* vlSelf);

VL_ATTR_COLD void Vt425_top___024root___eval_settle(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval_settle\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Init
    IData/*31:0*/ __VstlIterCount;
    CData/*0:0*/ __VstlContinue;
    // Body
    __VstlIterCount = 0U;
    vlSelfRef.__VstlFirstIteration = 1U;
    __VstlContinue = 1U;
    while (__VstlContinue) {
        if (VL_UNLIKELY((0x64U < __VstlIterCount))) {
#ifdef VL_DEBUG
            Vt425_top___024root___dump_triggers__stl(vlSelf);
#endif
            VL_FATAL_MT("/home/philpem/transputer/rtl/t425/t425_top.v", 9, "", "Settle region did not converge.");
        }
        __VstlIterCount = ((IData)(1U) + __VstlIterCount);
        __VstlContinue = 0U;
        if (Vt425_top___024root___eval_phase__stl(vlSelf)) {
            __VstlContinue = 1U;
        }
        vlSelfRef.__VstlFirstIteration = 0U;
    }
}

#ifdef VL_DEBUG
VL_ATTR_COLD void Vt425_top___024root___dump_triggers__stl(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___dump_triggers__stl\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if ((1U & (~ vlSelfRef.__VstlTriggered.any()))) {
        VL_DBG_MSGF("         No triggers active\n");
    }
    if ((1ULL & vlSelfRef.__VstlTriggered.word(0U))) {
        VL_DBG_MSGF("         'stl' region trigger index 0 is active: Internal 'stl' trigger - first iteration\n");
    }
}
#endif  // VL_DEBUG

VL_ATTR_COLD void Vt425_top___024root___stl_sequent__TOP__0(Vt425_top___024root* vlSelf);

VL_ATTR_COLD void Vt425_top___024root___eval_stl(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval_stl\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    if ((1ULL & vlSelfRef.__VstlTriggered.word(0U))) {
        Vt425_top___024root___stl_sequent__TOP__0(vlSelf);
    }
}

VL_ATTR_COLD void Vt425_top___024root___stl_sequent__TOP__0(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___stl_sequent__TOP__0\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelfRef.error = (5U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__state));
    vlSelfRef.t425_top__DOT__core__DOT__tgt_latch = 
        (vlSelfRef.t425_top__DOT__core__DOT__exe_next 
         + vlSelfRef.t425_top__DOT__core__DOT__exe_op);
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

VL_ATTR_COLD void Vt425_top___024root___eval_triggers__stl(Vt425_top___024root* vlSelf);

VL_ATTR_COLD bool Vt425_top___024root___eval_phase__stl(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___eval_phase__stl\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Init
    CData/*0:0*/ __VstlExecute;
    // Body
    Vt425_top___024root___eval_triggers__stl(vlSelf);
    __VstlExecute = vlSelfRef.__VstlTriggered.any();
    if (__VstlExecute) {
        Vt425_top___024root___eval_stl(vlSelf);
    }
    return (__VstlExecute);
}

#ifdef VL_DEBUG
VL_ATTR_COLD void Vt425_top___024root___dump_triggers__act(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___dump_triggers__act\n"); );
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
VL_ATTR_COLD void Vt425_top___024root___dump_triggers__nba(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___dump_triggers__nba\n"); );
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

VL_ATTR_COLD void Vt425_top___024root___ctor_var_reset(Vt425_top___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root___ctor_var_reset\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelf->clk = VL_RAND_RESET_I(1);
    vlSelf->reset = VL_RAND_RESET_I(1);
    vlSelf->load_en = VL_RAND_RESET_I(1);
    vlSelf->load_widx = VL_RAND_RESET_I(10);
    vlSelf->load_data = VL_RAND_RESET_I(32);
    vlSelf->trace_valid = VL_RAND_RESET_I(1);
    vlSelf->trace_pc = VL_RAND_RESET_I(32);
    vlSelf->trace_fn = VL_RAND_RESET_I(4);
    vlSelf->trace_op = VL_RAND_RESET_I(32);
    vlSelf->trace_a = VL_RAND_RESET_I(32);
    vlSelf->trace_b = VL_RAND_RESET_I(32);
    vlSelf->trace_c = VL_RAND_RESET_I(32);
    vlSelf->trace_wptr = VL_RAND_RESET_I(32);
    vlSelf->wr_valid = VL_RAND_RESET_I(1);
    vlSelf->wr_addr = VL_RAND_RESET_I(32);
    vlSelf->wr_data = VL_RAND_RESET_I(32);
    vlSelf->error = VL_RAND_RESET_I(1);
    vlSelf->t425_top__DOT__ram_rdata = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__ram_waddr = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__ram_wdata = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__ram_wr = VL_RAND_RESET_I(1);
    vlSelf->t425_top__DOT__core__DOT__areg = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__breg = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__creg = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__wptr = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__oreg = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__ireg = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__ibase = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__ibyte = VL_RAND_RESET_I(2);
    vlSelf->t425_top__DOT__core__DOT__fetch_addr = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__fetch_ibyte = VL_RAND_RESET_I(2);
    vlSelf->t425_top__DOT__core__DOT__insn_first = VL_RAND_RESET_I(1);
    vlSelf->t425_top__DOT__core__DOT__insn_pc = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__exe_fn = VL_RAND_RESET_I(4);
    vlSelf->t425_top__DOT__core__DOT__exe_op = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__exe_next = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__rd_addr = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__call_idx = VL_RAND_RESET_I(2);
    vlSelf->t425_top__DOT__core__DOT__state = VL_RAND_RESET_I(3);
    vlSelf->t425_top__DOT__core__DOT__dbyte = VL_RAND_RESET_I(8);
    vlSelf->t425_top__DOT__core__DOT__op_now = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__next_now = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__pc_now = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__tgt_now = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__a_local = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__a_nonloc = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__tgt_latch = VL_RAND_RESET_I(32);
    vlSelf->t425_top__DOT__core__DOT__adc_sum = VL_RAND_RESET_Q(33);
    for (int __Vi0 = 0; __Vi0 < 1024; ++__Vi0) {
        vlSelf->t425_top__DOT__ram__DOT__mem[__Vi0] = VL_RAND_RESET_I(32);
    }
    vlSelf->__Vtrigprevexpr___TOP__clk__0 = VL_RAND_RESET_I(1);
}
