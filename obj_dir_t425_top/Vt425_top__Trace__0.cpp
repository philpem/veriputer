// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Tracing implementation internals
#include "verilated_fst_c.h"
#include "Vt425_top__Syms.h"


void Vt425_top___024root__trace_chg_0_sub_0(Vt425_top___024root* vlSelf, VerilatedFst::Buffer* bufp);

void Vt425_top___024root__trace_chg_0(void* voidSelf, VerilatedFst::Buffer* bufp) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root__trace_chg_0\n"); );
    // Init
    Vt425_top___024root* const __restrict vlSelf VL_ATTR_UNUSED = static_cast<Vt425_top___024root*>(voidSelf);
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    if (VL_UNLIKELY(!vlSymsp->__Vm_activity)) return;
    // Body
    Vt425_top___024root__trace_chg_0_sub_0((&vlSymsp->TOP), bufp);
}

void Vt425_top___024root__trace_chg_0_sub_0(Vt425_top___024root* vlSelf, VerilatedFst::Buffer* bufp) {
    (void)vlSelf;  // Prevent unused variable warning
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root__trace_chg_0_sub_0\n"); );
    auto& vlSelfRef = std::ref(*vlSelf).get();
    // Init
    uint32_t* const oldp VL_ATTR_UNUSED = bufp->oldp(vlSymsp->__Vm_baseCode + 1);
    // Body
    if (VL_UNLIKELY(vlSelfRef.__Vm_traceActivity[0U])) {
        bufp->chgIData(oldp+0,(vlSelfRef.t425_top__DOT__ram__DOT__i),32);
    }
    if (VL_UNLIKELY(vlSelfRef.__Vm_traceActivity[1U])) {
        bufp->chgIData(oldp+1,(((4U == (IData)(vlSelfRef.t425_top__DOT__core__DOT__state))
                                 ? vlSelfRef.t425_top__DOT__core__DOT__rd_addr
                                 : vlSelfRef.t425_top__DOT__core__DOT__fetch_addr)),32);
        bufp->chgIData(oldp+2,(vlSelfRef.t425_top__DOT__ram_rdata),32);
        bufp->chgIData(oldp+3,(vlSelfRef.t425_top__DOT__ram_waddr),32);
        bufp->chgIData(oldp+4,(vlSelfRef.t425_top__DOT__ram_wdata),32);
        bufp->chgBit(oldp+5,(vlSelfRef.t425_top__DOT__ram_wr));
        bufp->chgIData(oldp+6,(vlSelfRef.t425_top__DOT__core__DOT__areg),32);
        bufp->chgIData(oldp+7,(vlSelfRef.t425_top__DOT__core__DOT__breg),32);
        bufp->chgIData(oldp+8,(vlSelfRef.t425_top__DOT__core__DOT__creg),32);
        bufp->chgIData(oldp+9,(vlSelfRef.t425_top__DOT__core__DOT__wptr),32);
        bufp->chgIData(oldp+10,(vlSelfRef.t425_top__DOT__core__DOT__oreg),32);
        bufp->chgIData(oldp+11,(vlSelfRef.t425_top__DOT__core__DOT__ireg),32);
        bufp->chgIData(oldp+12,(vlSelfRef.t425_top__DOT__core__DOT__ibase),32);
        bufp->chgCData(oldp+13,(vlSelfRef.t425_top__DOT__core__DOT__ibyte),2);
        bufp->chgIData(oldp+14,(vlSelfRef.t425_top__DOT__core__DOT__fetch_addr),32);
        bufp->chgCData(oldp+15,(vlSelfRef.t425_top__DOT__core__DOT__fetch_ibyte),2);
        bufp->chgBit(oldp+16,(vlSelfRef.t425_top__DOT__core__DOT__insn_first));
        bufp->chgIData(oldp+17,(vlSelfRef.t425_top__DOT__core__DOT__insn_pc),32);
        bufp->chgCData(oldp+18,(vlSelfRef.t425_top__DOT__core__DOT__exe_fn),4);
        bufp->chgIData(oldp+19,(vlSelfRef.t425_top__DOT__core__DOT__exe_op),32);
        bufp->chgIData(oldp+20,(vlSelfRef.t425_top__DOT__core__DOT__exe_next),32);
        bufp->chgIData(oldp+21,(vlSelfRef.t425_top__DOT__core__DOT__rd_addr),32);
        bufp->chgCData(oldp+22,(vlSelfRef.t425_top__DOT__core__DOT__call_idx),2);
        bufp->chgCData(oldp+23,(vlSelfRef.t425_top__DOT__core__DOT__state),3);
        bufp->chgBit(oldp+24,(vlSelfRef.t425_top__DOT__core__DOT__err_flag));
        bufp->chgCData(oldp+25,(vlSelfRef.t425_top__DOT__core__DOT__dbyte),8);
        bufp->chgCData(oldp+26,((0xfU & ((IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte) 
                                         >> 4U))),4);
        bufp->chgCData(oldp+27,((0xfU & (IData)(vlSelfRef.t425_top__DOT__core__DOT__dbyte))),4);
        bufp->chgIData(oldp+28,(vlSelfRef.t425_top__DOT__core__DOT__op_now),32);
        bufp->chgIData(oldp+29,(vlSelfRef.t425_top__DOT__core__DOT__next_now),32);
        bufp->chgIData(oldp+30,(vlSelfRef.t425_top__DOT__core__DOT__pc_now),32);
        bufp->chgIData(oldp+31,(vlSelfRef.t425_top__DOT__core__DOT__tgt_now),32);
        bufp->chgIData(oldp+32,(vlSelfRef.t425_top__DOT__core__DOT__a_local),32);
        bufp->chgIData(oldp+33,(vlSelfRef.t425_top__DOT__core__DOT__a_nonloc),32);
        bufp->chgIData(oldp+34,(vlSelfRef.t425_top__DOT__core__DOT__tgt_latch),32);
        bufp->chgQData(oldp+35,(vlSelfRef.t425_top__DOT__core__DOT__adc_sum),33);
        bufp->chgBit(oldp+37,(((1U & (IData)((vlSelfRef.t425_top__DOT__core__DOT__adc_sum 
                                              >> 0x20U))) 
                               != (1U & (IData)((vlSelfRef.t425_top__DOT__core__DOT__adc_sum 
                                                 >> 0x1fU))))));
    }
    bufp->chgBit(oldp+38,(vlSelfRef.clk));
    bufp->chgBit(oldp+39,(vlSelfRef.reset));
    bufp->chgBit(oldp+40,(vlSelfRef.load_en));
    bufp->chgSData(oldp+41,(vlSelfRef.load_widx),10);
    bufp->chgIData(oldp+42,(vlSelfRef.load_data),32);
    bufp->chgBit(oldp+43,(vlSelfRef.trace_valid));
    bufp->chgIData(oldp+44,(vlSelfRef.trace_pc),32);
    bufp->chgCData(oldp+45,(vlSelfRef.trace_fn),4);
    bufp->chgIData(oldp+46,(vlSelfRef.trace_op),32);
    bufp->chgIData(oldp+47,(vlSelfRef.trace_a),32);
    bufp->chgIData(oldp+48,(vlSelfRef.trace_b),32);
    bufp->chgIData(oldp+49,(vlSelfRef.trace_c),32);
    bufp->chgIData(oldp+50,(vlSelfRef.trace_wptr),32);
    bufp->chgBit(oldp+51,(vlSelfRef.wr_valid));
    bufp->chgIData(oldp+52,(vlSelfRef.wr_addr),32);
    bufp->chgIData(oldp+53,(vlSelfRef.wr_data),32);
    bufp->chgBit(oldp+54,(vlSelfRef.error));
}

void Vt425_top___024root__trace_cleanup(void* voidSelf, VerilatedFst* /*unused*/) {
    VL_DEBUG_IF(VL_DBG_MSGF("+    Vt425_top___024root__trace_cleanup\n"); );
    // Init
    Vt425_top___024root* const __restrict vlSelf VL_ATTR_UNUSED = static_cast<Vt425_top___024root*>(voidSelf);
    Vt425_top__Syms* const __restrict vlSymsp VL_ATTR_UNUSED = vlSelf->vlSymsp;
    // Body
    vlSymsp->__Vm_activity = false;
    vlSymsp->TOP.__Vm_traceActivity[0U] = 0U;
    vlSymsp->TOP.__Vm_traceActivity[1U] = 0U;
}
