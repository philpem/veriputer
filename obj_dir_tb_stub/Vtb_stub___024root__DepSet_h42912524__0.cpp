// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Design implementation internals
// See Vtb_stub.h for the primary calling header

#include "Vtb_stub__pch.h"
#include "Vtb_stub__Syms.h"
#include "Vtb_stub___024root.h"

#ifdef VL_DEBUG
VL_ATTR_COLD void Vtb_stub___024root___dump_triggers__act(Vtb_stub___024root* vlSelf);
#endif  // VL_DEBUG

void Vtb_stub___024root___eval_triggers__act(Vtb_stub___024root* vlSelf) {
    (void)vlSelf;  // Prevent unused variable warning
    Vtb_stub__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vtb_stub___024root___eval_triggers__act\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Body
    vlSelfRef.__VactTriggered.set(0U, ((IData)(vlSelfRef.clk) 
                                       & (~ (IData)(vlSelfRef.__Vtrigprevexpr___TOP__clk__0))));
    vlSelfRef.__Vtrigprevexpr___TOP__clk__0 = vlSelfRef.clk;
#ifdef VL_DEBUG
    if (VL_UNLIKELY(vlSymsp->_vm_contextp__->debug())) {
        Vtb_stub___024root___dump_triggers__act(vlSelf);
    }
#endif
}
