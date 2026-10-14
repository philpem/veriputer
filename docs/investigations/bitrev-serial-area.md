# Serial BITREV area investigation

**Decision:** retain the parallel BITREV implementation. A serial prototype
meets the instruction timing targets, but its FPGA mapping offers no useful
overall area advantage in the measured core configuration.

The investigation completed on 13 October 2026, using revision `a4a6405` as
the production baseline and `experiment/bitrev-algorithms` for the assessment.
It introduced no production RTL changes or `BITREV_ALGORITHM` parameter.

## Question

Could reversing one bit per clock reduce FPGA area while retaining the T425
timings of 36 clocks for `bitrevword` and `n+4` clocks for `bitrevnbits`?

The existing `bitrevword` reverses connections between bits; it needs no combinational logic
cells. `bitrevnbits` also uses a variable shift to select the reversed bits.
That shift was the candidate for an area reduction.

## Prototype and timing checks

The serial prototype uses a source register, an accumulator, a remaining-bit
counter and a busy flag. Each iteration shifts the source right and appends its
lowest bit to the accumulator:

```text
accumulator := (accumulator << 1) | (source & 1)
source := source >> 1
```

Word reversal takes 32 iterations. Counts from one through 63 take `n`
iterations; zero and counts of 64 or more return zero without iterating.
The integrated prototype reuses the core's existing serial execution and
deferred commit states. It adds no instruction states.

The checks passed:

| Check | Cases | Result |
| --- | ---: | --- |
| Production baseline | 576 | Existing values and timing preserved |
| Isolated serial datapath | 17,920 | Results and iteration counts correct |
| Integrated serial and parallel prototypes | 1,152 | Values and exact retirement counts correct |

The integrated checks cover both instruction timing modes, all four opcode
alignments, Error and HaltOnError preservation, elapsed timer ticks and reset.
Serial word reversal takes 34 native execution clocks and 36 accurate clocks.
For valid positive counts, serial bit reversal takes `n+2` native clocks and
`n+4` accurate clocks. Count zero takes one native clock or four accurate
clocks. The prototype's parallel selection takes one execution clock without
padding. These counts exclude prefixes and instruction fetch waits.

The production parallel implementation still uses the existing accurate-mode
padding. The prototype's fast selection is not a shipped option.

## Reference behaviour

The valid unsigned count range for `bitrevnbits` is zero through 32, inclusive.
The compiler writer's guide leaves larger counts and the final C register
undefined. The repository preserves C and uses the following convention for
larger counts: reverse the full word and shift it left by `n-32` for counts
33 through 63; return zero for counts of 64 or more.

Direct inspection of the external T425A reference vectors confirmed these
register and Error conventions in 160 word-reversal records and 84,480
bit-reversal records, covering counts zero through 65. This was a comparison
of recorded silicon results with the formulas, not a new RTL run of TVS.
The observed larger-count results do not make them architecturally defined.

The primary references are:

- [SGS-Thomson Microelectronics (1996a)](../reference.md#sgs-thomson-t425), table 11.22:
  36 clocks and `n+4` clocks.
- [Inmos (1988)](../reference.md#inmos-compiler-guide), section 8.2 and
  appendices D.5.1, F.2 and F.4: count range, timings and register effects.

See [References and acknowledgements](../reference.md) for the documents.

## Isolated block mapping

Yosys 0.52 mapped the separate blocks to Xilinx 7-series resources:

| Implementation | LUTs | Flip-flops |
| --- | ---: | ---: |
| Parallel word reversal | 0 | 0 |
| Parallel bit reversal with variable shift | 224 | 0 |
| Serial word and bit reversal | 52 | 71 |

These figures suggested a substantial LUT saving. They omit the core's
existing logic sharing and the extra result selection and control needed to
integrate the serial unit.

## Integrated core mapping

The matched core runs used Yosys 0.52, revision
`fee39a3284c90249e1d9684cf6944ffbbcbb8f90`, with these settings:

| Setting | Value |
| --- | --- |
| Top module | `t425_core` |
| Target family | Xilinx 7-series, `xc7` |
| Additional instructions | `INCLUDE_T800_OPS=1` |
| Instruction timing | `ACCURATE_INSTRUCTION_TIMING=1` |
| Timer policy | `VIRTUAL_TICK=0` |
| Other algorithm selections | Identical defaults |

Only the prototype BITREV selection differed. Both runs used the same source
files, whose SHA-256 hashes remained unchanged throughout the comparison.
The flow ran full `synth_xilinx` mapping, including ABC, with flattening and
without I/O pads or clock buffers. It did not place or route the design.

| Core resource | Serial | Parallel | Serial minus parallel |
| --- | ---: | ---: | ---: |
| LUTs, total of LUT1 through LUT6 | 21,852 | 21,977 | −125 |
| Flip-flops, FDRE and FDSE | 4,537 | 4,466 | +71 |
| MUXF7 | 1,076 | 1,119 | −43 |
| MUXF8 | 340 | 318 | +22 |
| CARRY4 | 1,228 | 1,224 | +4 |
| DSP48E1 | 0 | 0 | 0 |
| Yosys estimated logic cells | 16,152 | 16,149 | +3 |

Serial saves 0.57% of LUTs but adds 1.59% more flip-flops. The estimated logic
cell counts are effectively equal. Mapping also changes the distribution of
LUT sizes across the core, so the difference is not an isolated BITREV cost.
These estimates do not establish occupied slices, device fit or maximum clock
frequency.

An earlier generic synthesis run stopped before ABC and used
`VIRTUAL_TICK=1`. It reported 89,449 serial primitives against 89,416 parallel
primitives. Those counts are not FPGA area and are not directly comparable
with the mapped real-time profile above.

## Evidence and reconsideration

The tables above preserve the historical measurements. The assessment prototype
and its logs are not checked in, so a clean checkout cannot reproduce the serial
comparison. Production behaviour is covered by `tests/test_debug_ops.py` and
`tests/test_instruction_timing.py`;
repeat the matched mapping after recreating the prototype before changing the
area decision.

The historical mapping method was:

```text
read_verilog -I<prototype-rtl> <prototype source files>
chparam -set INCLUDE_T800_OPS 1 -set ACCURATE_INSTRUCTION_TIMING 1 \
        -set VIRTUAL_TICK 0 -set BITREV_ALGORITHM <0 or 1> t425_core
hierarchy -check -top t425_core
synth_xilinx -family xc7 -top t425_core -flatten -noiopad -noclkbuf
stat
```

This method requires the assessment prototype. Production RTL does not accept
`BITREV_ALGORITHM`.

Revisit the decision if a shared serial datapath can avoid the added registers
or if another target shows a material integrated area saving. Use matched
whole-core mapping and the same instruction timing checks before adopting it.
