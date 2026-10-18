// Software setup with the model-specific accepted-decode boundary checks.
// Include the generated Vt425_top declarations before this header.
#pragma once
#include "parallel_boot.h"
#include "scheduler_image.h"

namespace scheduler_fixture {
struct Prepared {
  Vt425_top d;
  ParallelBoot boot;
  void edge() {
    d.clk_i=1;d.eval();d.clk_i=0;d.eval();
    if(!d.rst_i)boot.observe(d);
  }
  Prepared(const std::map<uint32_t,uint32_t>& initial,uint32_t descriptor,
           uint32_t a,uint32_t b,uint32_t c,uint32_t flags,
           const uint32_t* fronts,const uint32_t* backs,
           uint32_t entry=0x80000070u,const Bytes &preparation={},
           uint32_t setup_pc=0x80000c00u) {
    auto path=image(initial,descriptor,a,b,c,flags,fronts,backs,entry,preparation,setup_pc);
    boot.load(path.c_str());d.rst_i=1;boot.reset_inputs(d);edge();
    d.rst_i=0;d.eval();boot.run(d,[&](){edge();});
    bool saw_setup=false,ready=false;
    for(unsigned guard=0;guard<10000;++guard) {
      auto*r=d.rootp->t425_top;d.eval();
      if(r->core__DOT__state==1 && r->core__DOT__pc_now>=setup_pc &&
         r->core__DOT__pc_now<0x80000f00u)saw_setup=true;
      if(saw_setup && r->core__DOT__state==1 && r->core__DOT__body_en &&
         r->core__DOT__dec_op_ok && r->core__DOT__pc_now==entry) {ready=true;break;}
      edge();if(d.error_o)throw std::runtime_error("CPU error during scheduler setup");
    }
    auto*r=d.rootp->t425_top;
    if(!ready || r->core__DOT__wdesc!=descriptor || r->core__DOT__areg!=a ||
       r->core__DOT__breg!=b || r->core__DOT__creg!=c || r->core__DOT__status_reg!=flags ||
       r->core__DOT__fptr0!=fronts[0] || r->core__DOT__bptr0!=backs[0] ||
       r->core__DOT__fptr1!=fronts[1] || r->core__DOT__bptr1!=backs[1])
      throw std::runtime_error("incorrect scheduler software entry state");
  }
};
}
