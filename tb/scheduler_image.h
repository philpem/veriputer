// Instruction image construction for simulation scheduler fixtures.
#pragma once
#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

namespace scheduler_fixture {
using Bytes = std::vector<uint8_t>;
inline void prefix(Bytes &out, uint32_t value, bool negative) {
  if(value>15) {prefix(out,value>>4,negative);out.push_back(0x20|((negative?~value:value)&15));}
  else out.push_back((negative?0x60:0x20)|(value&15));
}
inline void direct(Bytes &out, unsigned fn, uint32_t word) {
  int32_t arg=static_cast<int32_t>(word);
  if(arg<0)prefix(out,(~word)>>4,true);else if(word>15)prefix(out,word>>4,false);
  out.push_back((fn<<4)|(word&15));
}
inline void opr(Bytes &out, uint32_t op) {direct(out,15,op);}
inline void ldc(Bytes &out, uint32_t value) {direct(out,4,value);}
inline void store(Bytes &out,uint32_t address,uint32_t value) {
  ldc(out,value);ldc(out,address);direct(out,14,0);
}
inline void jump(Bytes &out,uint32_t address,uint32_t target) {
  size_t length=1;
  for(unsigned guard=0;guard<16;++guard) {
    Bytes encoded;direct(encoded,0,target-address-uint32_t(length));
    if(encoded.size()==length){out.insert(out.end(),encoded.begin(),encoded.end());return;}
    length=encoded.size();
  }
  throw std::runtime_error("scheduler fixture jump did not converge");
}
inline Bytes link_stream(const Bytes &payload) {
  Bytes loader;
  ldc(loader,0x80000070u);direct(loader,7,0);ldc(loader,payload.size());opr(loader,7);
  ldc(loader,0x80001000u);opr(loader,0x3c);
  ldc(loader,0);ldc(loader,0);ldc(loader,0);
  jump(loader,0x80000f00u+loader.size(),0x80000070u);
  Bytes primary;
  direct(primary,13,0);direct(primary,13,0);direct(primary,13,0);
  direct(primary,7,0);ldc(primary,0x80000fe0u);direct(primary,14,0);
  ldc(primary,0x80000fe0u);opr(primary,0x3c);
  store(primary,0x80000024u,0x80000000u);store(primary,0x80000028u,0x80000000u);
  ldc(primary,0x80000f00u);direct(primary,7,0);ldc(primary,loader.size());opr(primary,7);
  ldc(primary,0x80000f00u);opr(primary,6);
  if(primary.size()>255 || loader.size()>192 || payload.empty() || payload.size()>3728)
    throw std::runtime_error("scheduler fixture exceeds boot reservation");
  Bytes stream{uint8_t(primary.size())};stream.insert(stream.end(),primary.begin(),primary.end());
  stream.insert(stream.end(),loader.begin(),loader.end());stream.insert(stream.end(),payload.begin(),payload.end());
  return stream;
}
inline std::string image(const std::map<uint32_t,uint32_t> &initial,
                         uint32_t descriptor,uint32_t a,uint32_t b,uint32_t c,
                         uint32_t flags,const uint32_t *fronts,const uint32_t *backs,
                         uint32_t entry, const Bytes &preparation = {},
                         uint32_t setup_pc=0x80000c00u) {
  constexpr uint32_t base=0x80000070u;
  Bytes setup;
  if(!(descriptor&1)) {
    auto lead=[&](uint32_t launch){Bytes out;store(out,(descriptor&~1u)-4,launch);
      ldc(out,descriptor);opr(out,0x39);opr(out,0x15);return out;};
    auto leading=lead(setup_pc);
    setup=lead(setup_pc+leading.size());
    if(setup.size()!=leading.size())throw std::runtime_error("unstable launch encoding");
  }
  setup.insert(setup.end(),preparation.begin(),preparation.end());
  // Restore all seed words AFTER priority entry, since RUNP saves the low
  // context to reserved registers. The jump vector's overwritten word is
  // restored here while executing safely outside the measured instruction.
  for(const auto &word:initial)store(setup,word.first,word.second);
  for(unsigned pri=0;pri<2;pri++) {
    ldc(setup,fronts[pri]);opr(setup,pri?0x1c:0x18);
    ldc(setup,backs[pri]);opr(setup,pri?0x17:0x50);
  }
  // Synthetic-idle cases deliberately install NotProcess with GAJW. They
  // remain tagged helper subcases, rather than normal dispatcher scenarios.
  ldc(setup,descriptor);opr(setup,0x3c);
  if(flags & 0x80000000u)opr(setup,0x10); // SETERR before arming HaltOnError.
  if(flags & 0x80u)opr(setup,0x58); // SETHALTERR.
  ldc(setup,c);ldc(setup,b);ldc(setup,a);
  jump(setup,setup_pc+setup.size(),entry);
  if(setup_pc+setup.size()>0x80000f00u)throw std::runtime_error("scheduler setup overlaps loader");
  Bytes payload(setup_pc-base,0);
  for(const auto &word:initial)if(word.first>=base && word.first<setup_pc)
    for(unsigned lane=0;lane<4;lane++)payload[word.first-base+lane]=(word.second>>(8*lane))&255;
  Bytes vector;jump(vector,base,setup_pc);std::copy(vector.begin(),vector.end(),payload.begin());
  payload.insert(payload.end(),setup.begin(),setup.end());
  std::string pattern=(std::filesystem::temp_directory_path()/"scheduler-fixture-XXXXXX").string();
  std::vector<char> name(pattern.begin(),pattern.end());name.push_back(0);
  if(!mkdtemp(name.data()))throw std::runtime_error("cannot create scheduler fixture");
  const auto path=std::filesystem::path(name.data())/"payload.bin";
  auto write=[](const std::filesystem::path &p,const Bytes &bytes){
    std::ofstream file(p,std::ios::binary);file.write(reinterpret_cast<const char*>(bytes.data()),bytes.size());
    file.close();if(!file)throw std::runtime_error("cannot write scheduler fixture");};
  write(path,payload);write(path.string()+".boot",link_stream(payload));return path.string();
}
}

namespace scheduler_fixture {
inline Bytes event_wait_preparation(uint32_t highdesc=0x80000400u,
                                    uint32_t stub=0x80000b00u,
                                    uint32_t buffer=0x80000b80u) {
  Bytes handler, preparation;
  ldc(handler,buffer);ldc(handler,0x80000020u);ldc(handler,1);opr(handler,7);opr(handler,0x15);
  for(size_t offset=0;offset<handler.size();offset+=4) {
    uint32_t word=0;
    for(unsigned lane=0;lane<4 && offset+lane<handler.size();lane++)word|=uint32_t(handler[offset+lane])<<(8*lane);
    store(preparation,stub+offset,word);
  }
  store(preparation,(highdesc&~1u)-4,stub);ldc(preparation,highdesc);opr(preparation,0x39);
  return preparation;
}
}
