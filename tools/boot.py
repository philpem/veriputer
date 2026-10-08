"""boot.py - host-peer + link-engine boot receiver model (Phase 4d).

Implements the T425 boot-from-link protocol (t425.pdf section 3.5 "Boot-
strap" and section 3.6 "Peek and poke") at the parallel-link byte
interface. The boot receiver lives in the link ENGINE, not in CPU
microcode: the transputer is ready to receive the first byte within two
processor cycles of Reset going low (section 3.5), long before any CPU
instruction could run.

Protocol (as implemented here, verified against t425.pdf 3.5/3.6):

  * The first byte received on the bootstrapping link is the control byte.
  * control > 1  : it is the quantity N of bytes to load. The next N bytes
      are written to internal memory starting at MemStart (0x80000070),
      and the transputer then starts executing at MemStart as a LOW
      priority process with A = B = C = 0. The memory immediately above
      the loaded code is used as work space (Wptr = MemStart + N, rounded
      up to a word boundary).
  * control == 0 : poke. Eight more bytes follow: the first four are a
      little-endian word address, the second four a little-endian word;
      the word is written to that address. The transputer returns to the
      waiting state.
  * control == 1 : peek. Four more bytes follow: a little-endian word
      address. The word at that address is sent back, little-endian, on
      the OUTPUT channel of the SAME link. The transputer returns to the
      waiting state.
  * Any number of pokes/peeks may precede the count-load; the address and
      data must travel on the same link as the control byte.

`HostPeer` drives the byte streams; `BootReceiver` consumes them and
mutates `Machine.mem` directly (the engine is a second RAM master, so
boot DMA is invisible to the commit trace, exactly like hard-channel
transfer data). `boot_program` wires the two together and starts the
machine at MemStart.
"""

M32 = 0xFFFFFFFF
MEM_START = 0x80000070
NOT_PROCESS_P = 0x80000000


def _align4(x):
    return (x + 3) & ~3


def _le_word(data):
    """Four little-endian bytes -> word."""
    return (data[0] | (data[1] << 8) | (data[2] << 16) | (data[3] << 24)) & M32


def _le_bytes(word):
    return bytes(((word >> (8 * i)) & 0xFF) for i in range(4))


class BootReceiver:
    """Engine-side boot receiver (t425.pdf 3.5/3.6).

    The transputer can be bootstrapped on ANY link; the control byte
    selects the bootstrapping link for the transaction. `control()` is the
    engine's handling of one control byte plus its payload; a peek returns
    the four reply bytes, everything else returns None.
    """

    def __init__(self, machine, mem_start=MEM_START):
        self.m = machine
        self.mem_start = mem_start
        self.booted = False
        self.workspace = None      # set by a completed count-load

    def control(self, link, ctrl, payload):
        if self.booted:
            raise ValueError('boot receiver already completed a count-load')
        if ctrl == 0:                                   # poke
            if len(payload) < 8:
                raise ValueError('poke needs 8 payload bytes')
            addr = _le_word(payload[0:4])
            word = _le_word(payload[4:8])
            self.m.mem.w32(addr, word)
            return None
        if ctrl == 1:                                   # peek
            if len(payload) < 4:
                raise ValueError('peek needs 4 payload bytes')
            addr = _le_word(payload[0:4])
            return _le_bytes(self.m.mem.r32(addr))
        # count load: ctrl > 1
        if len(payload) < ctrl:
            raise ValueError('count-load payload shorter than the count')
        for i in range(ctrl):
            self.m.mem.w8((self.mem_start + i) & M32, payload[i])
        self.workspace = _align4(self.mem_start + ctrl)
        self.booted = True
        return None

    def apply(self):
        """Start the loaded image: Iptr = MemStart, low priority, A=B=C=0,
        workspace above the loaded code (t425.pdf 3.5/table 3.3)."""
        if not self.booted:
            raise ValueError('no count-load has completed')
        self.m.Iptr = self.mem_start & M32
        self.m.A = self.m.B = self.m.C = 0
        self.m._update_wdesc(self.workspace | 1)


class HostPeer:
    """The iserver-like host end of a boot link: builds the control byte +
    payload transactions and collects peek replies."""

    def __init__(self, receiver, link=0):
        self.rx = receiver
        self.link = link
        self.peeks = []            # (addr, word) replies read back

    def count_load(self, program):
        program = bytes(program)
        if not (1 < len(program) <= 255):
            raise ValueError('count-load needs 2..255 bytes (control byte > 1)')
        return self.rx.control(self.link, len(program), program)

    def poke(self, addr, word):
        payload = _le_bytes(addr) + _le_bytes(word)
        return self.rx.control(self.link, 0, payload)

    def peek(self, addr):
        reply = self.rx.control(self.link, 1, _le_bytes(addr))
        word = _le_word(reply)
        self.peeks.append((addr & M32, word))
        return word


def boot_program(machine, program, link=0, receiver=None, mem_start=MEM_START):
    """Count-load `program` onto `link` and start it at MemStart.

    Returns the BootReceiver so callers can inspect the workspace. Mirrors
    the RTL sequence: the engine receives the bytes, then the core begins
    fetching at MemStart.
    """
    rx = receiver if receiver is not None else BootReceiver(machine, mem_start=mem_start)
    host = HostPeer(rx, link)
    host.count_load(program)
    rx.apply()
    return rx
