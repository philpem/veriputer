// Verilated -*- C++ -*-
// DESCRIPTION: Verilator output: Model implementation (design independent parts)

#include "Vt425_top__pch.h"

//============================================================
// Constructors

Vt425_top::Vt425_top(VerilatedContext* _vcontextp__, const char* _vcname__)
    : VerilatedModel{*_vcontextp__}
    , vlSymsp{new Vt425_top__Syms(contextp(), _vcname__, this)}
    , clk{vlSymsp->TOP.clk}
    , reset{vlSymsp->TOP.reset}
    , load_en{vlSymsp->TOP.load_en}
    , trace_valid{vlSymsp->TOP.trace_valid}
    , trace_fn{vlSymsp->TOP.trace_fn}
    , wr_valid{vlSymsp->TOP.wr_valid}
    , error{vlSymsp->TOP.error}
    , load_widx{vlSymsp->TOP.load_widx}
    , load_data{vlSymsp->TOP.load_data}
    , trace_pc{vlSymsp->TOP.trace_pc}
    , trace_op{vlSymsp->TOP.trace_op}
    , trace_a{vlSymsp->TOP.trace_a}
    , trace_b{vlSymsp->TOP.trace_b}
    , trace_c{vlSymsp->TOP.trace_c}
    , trace_wptr{vlSymsp->TOP.trace_wptr}
    , wr_addr{vlSymsp->TOP.wr_addr}
    , wr_data{vlSymsp->TOP.wr_data}
    , rootp{&(vlSymsp->TOP)}
{
    // Register model with the context
    contextp()->addModel(this);
}

Vt425_top::Vt425_top(const char* _vcname__)
    : Vt425_top(Verilated::threadContextp(), _vcname__)
{
}

//============================================================
// Destructor

Vt425_top::~Vt425_top() {
    delete vlSymsp;
}

//============================================================
// Evaluation function

#ifdef VL_DEBUG
void Vt425_top___024root___eval_debug_assertions(Vt425_top___024root* vlSelf);
#endif  // VL_DEBUG
void Vt425_top___024root___eval_static(Vt425_top___024root* vlSelf);
void Vt425_top___024root___eval_initial(Vt425_top___024root* vlSelf);
void Vt425_top___024root___eval_settle(Vt425_top___024root* vlSelf);
void Vt425_top___024root___eval(Vt425_top___024root* vlSelf);

void Vt425_top::eval_step() {
    VL_DEBUG_IF(VL_DBG_MSGF("+++++TOP Evaluate Vt425_top::eval_step\n"); );
#ifdef VL_DEBUG
    // Debug assertions
    Vt425_top___024root___eval_debug_assertions(&(vlSymsp->TOP));
#endif  // VL_DEBUG
    vlSymsp->__Vm_deleter.deleteAll();
    if (VL_UNLIKELY(!vlSymsp->__Vm_didInit)) {
        vlSymsp->__Vm_didInit = true;
        VL_DEBUG_IF(VL_DBG_MSGF("+ Initial\n"););
        Vt425_top___024root___eval_static(&(vlSymsp->TOP));
        Vt425_top___024root___eval_initial(&(vlSymsp->TOP));
        Vt425_top___024root___eval_settle(&(vlSymsp->TOP));
    }
    VL_DEBUG_IF(VL_DBG_MSGF("+ Eval\n"););
    Vt425_top___024root___eval(&(vlSymsp->TOP));
    // Evaluate cleanup
    Verilated::endOfEval(vlSymsp->__Vm_evalMsgQp);
}

//============================================================
// Events and timing
bool Vt425_top::eventsPending() { return false; }

uint64_t Vt425_top::nextTimeSlot() {
    VL_FATAL_MT(__FILE__, __LINE__, "", "No delays in the design");
    return 0;
}

//============================================================
// Utilities

const char* Vt425_top::name() const {
    return vlSymsp->name();
}

//============================================================
// Invoke final blocks

void Vt425_top___024root___eval_final(Vt425_top___024root* vlSelf);

VL_ATTR_COLD void Vt425_top::final() {
    Vt425_top___024root___eval_final(&(vlSymsp->TOP));
}

//============================================================
// Implementations of abstract methods from VerilatedModel

const char* Vt425_top::hierName() const { return vlSymsp->name(); }
const char* Vt425_top::modelName() const { return "Vt425_top"; }
unsigned Vt425_top::threads() const { return 1; }
void Vt425_top::prepareClone() const { contextp()->prepareClone(); }
void Vt425_top::atClone() const {
    contextp()->threadPoolpOnClone();
}
