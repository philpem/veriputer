#!/usr/bin/env python3
"""tpasm - minimal Transputer assembler for test programs.

Syntax:
    label:  mnemonic [operand]     ; comment
    .org <expr>                    ; set location counter
    .word <expr>[,<expr>...]       ; little-endian 32-bit words
    .byte <expr>[,<expr>...]       ; bytes

- Direct instructions (j, ldlp, pfix, ldnl, ldc, ldnlp, nfix, ldl, adc, call,
  cj, ajw, eqc, stl, stnl, opr) take one operand: decimal, 0x hex, or a label.
- j/cj/call operands are byte offsets relative to the following instruction;
  a label operand is converted to `label - next_insn` automatically.
- Secondary instructions take no operand and encode as pfix*/opr.
- `opr <expr>` emits a raw secondary with the given function value.

Forward references converge by fixed-point iteration over the label table.
"""

import argparse
import re
import sys

from tp_isa import F, F_REL, SECONDARY, encode_direct, encode_opr, encode_rel

LABEL_RE = re.compile(r'^([A-Za-z_]\w*):\s*(.*)$')
DIRECT_NAMES = {k: v for k, v in F.items()}


class AsmError(Exception):
    def __init__(self, lineno, msg):
        super().__init__(f"line {lineno}: {msg}")


def parse_lines(text):
    """-> list of (lineno, kind, mnem, argstr, raw)"""
    items = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split(';', 1)[0].strip()
        if not line:
            continue
        m = LABEL_RE.match(line)
        if m:
            line = m.group(2).strip()
            items.append((lineno, 'label', m.group(1), None, raw))
            if not line:
                continue
        parts = line.split(None, 1)
        mnem = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else None
        if mnem.startswith('.'):
            items.append((lineno, 'directive', mnem[1:], arg, raw))
        else:
            items.append((lineno, 'insn', mnem, arg, raw))
    return items


def parse_operand(s, labels, lineno):
    """Evaluate an operand: integer literal, label, or label+/-offset."""
    if s is None or s == '':
        raise AsmError(lineno, "missing operand")
    s = s.strip()
    if re.fullmatch(r'[A-Za-z_]\w*', s):
        if s in labels:
            return labels[s], True
        return None, True          # unresolved (forward) reference
    if re.fullmatch(r'[A-Za-z_]\w*\s*[+-]\s*.+', s):
        # label +/- offset, where the offset is a constant (frag+0x80000000
        # for absolute addresses) or another label (child-go for relative
        # byte distances); both resolve in the second pass
        m = re.fullmatch(r'([A-Za-z_]\w*)\s*([+-])\s*(\S+)', s)
        name, sign, off = m.groups()
        if name not in labels:
            return None, True
        base = labels[name]
        if re.fullmatch(r'[A-Za-z_]\w*', off):
            if off not in labels:
                return None, True
            delta = labels[off]
        else:
            delta = int(off, 0)
        val = base + delta if sign == '+' else base - delta
        # wrap into the signed 32-bit range, as for literals
        val &= 0xFFFFFFFF
        if val >= 0x80000000:
            val -= 0x100000000
        return val, True
    try:
        val = int(s, 0)
    except ValueError:
        raise AsmError(lineno, f"bad operand '{s}'")
    # wrap into the signed 32-bit range (0xFFFFFFFF == -1, as the hardware sees it)
    val &= 0xFFFFFFFF
    if val >= 0x80000000:
        val -= 0x100000000
    return val, False


def assemble(text, org=0):
    """Assemble -> (bytes, labels dict). Iterates to fixed point."""
    items = parse_lines(text)
    labels = {}
    for _ in range(16):
        out = bytearray()
        addr = org
        newlabels = {}
        unresolved = []
        for lineno, kind, mnem, argstr, raw in items:
            if kind == 'label':
                if mnem in newlabels:
                    raise AsmError(lineno, f"duplicate label '{mnem}'")
                newlabels[mnem] = addr
                continue
            if kind == 'directive':
                if mnem == 'org':
                    addr, _ = parse_operand(argstr, labels, lineno)
                    if addr is None:
                        raise AsmError(lineno, ".org with unresolved label")
                elif mnem == 'word':
                    for e in argstr.split(','):
                        v, _ = parse_operand(e, labels, lineno)
                        if v is None:
                            v = 0
                            unresolved.append(lineno)
                        out += (v & 0xFFFFFFFF).to_bytes(4, 'little')
                        addr += 4
                elif mnem == 'byte':
                    for e in argstr.split(','):
                        v, _ = parse_operand(e, labels, lineno)
                        if v is None:
                            v = 0
                            unresolved.append(lineno)
                        out.append(v & 0xFF)
                        addr += 1
                else:
                    raise AsmError(lineno, f"unknown directive '.{mnem}'")
                continue
            # instruction
            if mnem in SECONDARY and mnem not in DIRECT_NAMES:
                if argstr:
                    raise AsmError(lineno, f"'{mnem}' takes no operand")
                enc = encode_opr(SECONDARY[mnem])
            elif mnem in DIRECT_NAMES:
                op = DIRECT_NAMES[mnem]
                val, is_label = parse_operand(argstr, labels, lineno)
                if val is None:
                    val = 0
                    unresolved.append(lineno)
                if op in F_REL and is_label:
                    enc = encode_rel(op, addr, val)
                else:
                    enc = encode_direct(op, val)
            elif mnem == 'opr':
                val, _ = parse_operand(argstr, labels, lineno)
                if val is None:
                    val = 0
                    unresolved.append(lineno)
                enc = encode_opr(val)
            else:
                raise AsmError(lineno, f"unknown mnemonic '{mnem}'")
            out += enc
            addr += len(enc)
        if not unresolved and newlabels == labels:
            return bytes(out), newlabels
        labels = newlabels
    raise AsmError(0, "did not converge (check for duplicate/undefined labels)")


def assemble_file(input, output, listing=None):
    """Write an assembled binary and optional label listing; propagate errors."""
    with open(input) as f:
        text = f.read()
    blob, labels = assemble(text)
    with open(output, 'wb') as f:
        f.write(blob)
    if listing:
        with open(listing, 'w') as f:
            for name, addr in sorted(labels.items(), key=lambda kv: kv[1]):
                f.write(f"{addr:08x}  {name}\n")
    print(f"{output}: {len(blob)} bytes, {len(labels)} labels")


def main():
    ap = argparse.ArgumentParser(description="Transputer test assembler")
    ap.add_argument('input')
    ap.add_argument('-o', '--output', required=True)
    ap.add_argument('-l', '--listing')
    args = ap.parse_args()
    assemble_file(args.input, args.output, args.listing)


if __name__ == '__main__':
    sys.exit(main())
