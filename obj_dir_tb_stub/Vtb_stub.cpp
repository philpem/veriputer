// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Model implementation (design independent parts)

#include "Vtb_stub__pch.h"

//============================================================
// Constructors

Vtb_stub::Vtb_stub(VerilatedContext* _vcontextp__, const char* _vcname__)
    : VerilatedModel{*_vcontextp__}
    , vlSymsp{new Vtb_stub__Syms(contextp(), _vcname__, this)}
    , clk{vlSymsp->TOP.clk}
    , reset{vlSymsp->TOP.reset}
    , mem_wr{vlSymsp->TOP.mem_wr}
    , trace_valid{vlSymsp->TOP.trace_valid}
    , trace_fn{vlSymsp->TOP.trace_fn}
    , done{vlSymsp->TOP.done}
    , mem_addr{vlSymsp->TOP.mem_addr}
    , mem_wdata{vlSymsp->TOP.mem_wdata}
    , mem_rdata{vlSymsp->TOP.mem_rdata}
    , trace_pc{vlSymsp->TOP.trace_pc}
    , trace_op{vlSymsp->TOP.trace_op}
    , trace_a{vlSymsp->TOP.trace_a}
    , trace_b{vlSymsp->TOP.trace_b}
    , trace_c{vlSymsp->TOP.trace_c}
    , trace_wptr{vlSymsp->TOP.trace_wptr}
    , rootp{&(vlSymsp->TOP)}
{
    // Register model with the context
    contextp()->addModel(this);
}

Vtb_stub::Vtb_stub(const char* _vcname__)
    : Vtb_stub(Verilated::threadContextp(), _vcname__)
{
}

//============================================================
// Destructor

Vtb_stub::~Vtb_stub() {
    delete vlSymsp;
}

//============================================================
// Evaluation function

#ifdef VL_DEBUG
void Vtb_stub___024root___eval_debug_assertions(Vtb_stub___024root* vlSelf);
#endif  // VL_DEBUG
void Vtb_stub___024root___eval_static(Vtb_stub___024root* vlSelf);
void Vtb_stub___024root___eval_initial(Vtb_stub___024root* vlSelf);
void Vtb_stub___024root___eval_settle(Vtb_stub___024root* vlSelf);
void Vtb_stub___024root___eval(Vtb_stub___024root* vlSelf);

void Vtb_stub::eval_step() {
    VL_DEBUG_IF(VL_DBG_MSGF("+++++TOP Evaluate Vtb_stub::eval_step\n"); );
#ifdef VL_DEBUG
    // Debug assertions
    Vtb_stub___024root___eval_debug_assertions(&(vlSymsp->TOP));
#endif  // VL_DEBUG
    vlSymsp->__Vm_deleter.deleteAll();
    if (VL_UNLIKELY(!vlSymsp->__Vm_didInit)) {
        vlSymsp->__Vm_didInit = true;
        VL_DEBUG_IF(VL_DBG_MSGF("+ Initial\n"););
        Vtb_stub___024root___eval_static(&(vlSymsp->TOP));
        Vtb_stub___024root___eval_initial(&(vlSymsp->TOP));
        Vtb_stub___024root___eval_settle(&(vlSymsp->TOP));
    }
    VL_DEBUG_IF(VL_DBG_MSGF("+ Eval\n"););
    Vtb_stub___024root___eval(&(vlSymsp->TOP));
    // Evaluate cleanup
    Verilated::endOfEval(vlSymsp->__Vm_evalMsgQp);
}

//============================================================
// Events and timing
bool Vtb_stub::eventsPending() { return false; }

uint64_t Vtb_stub::nextTimeSlot() {
    VL_FATAL_MT(__FILE__, __LINE__, "", "No delays in the design");
    return 0;
}

//============================================================
// Utilities

const char* Vtb_stub::name() const {
    return vlSymsp->name();
}

//============================================================
// Invoke final blocks

void Vtb_stub___024root___eval_final(Vtb_stub___024root* vlSelf);

VL_ATTR_COLD void Vtb_stub::final() {
    Vtb_stub___024root___eval_final(&(vlSymsp->TOP));
}

//============================================================
// Implementations of abstract methods from VerilatedModel

const char* Vtb_stub::hierName() const { return vlSymsp->name(); }
const char* Vtb_stub::modelName() const { return "Vtb_stub"; }
unsigned Vtb_stub::threads() const { return 1; }
void Vtb_stub::prepareClone() const { contextp()->prepareClone(); }
void Vtb_stub::atClone() const {
    contextp()->threadPoolpOnClone();
}
