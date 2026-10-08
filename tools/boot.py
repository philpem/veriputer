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
      priority process with A = B = 0 and C = the bootstrapping link's
      input-channel word (FINDINGS F12). The memory immediately above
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
PORT_BASE = 0x80000000


def link_in_word(link):
    """The boot link's input-channel word: 0x80000000 + 4*(4 + link)."""
    return (PORT_BASE + 4 * (4 + link)) & M32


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
        self.link = 0              # bootstrapping link (set by control())

    def control(self, link, ctrl, payload):
        if self.booted:
            raise ValueError('boot receiver already completed a count-load')
        self.link = link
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
        """Start the loaded image: Iptr = MemStart, low priority,
        workspace above the loaded code, A = B = 0 and C = the boot link's
        input-channel word (t425.pdf 3.5/table 3.3; the pahihu t4 emulator
        resolves the ambiguous 'C = the ID of the bootstrapping link' as
        CReg = Link0In - FINDINGS F12)."""
        if not self.booted:
            raise ValueError('no count-load has completed')
        self.m.Iptr = self.mem_start & M32
        self.m.A = self.m.B = 0
        self.m.C = link_in_word(self.link)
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


class StreamHost:
    """Host peer that owns the wire on a boot link and streams a raw byte
    sequence into the core's in-channel transport, throttled by the per-byte
    ack (the same handshake RTL link_port uses).

    This is the golden-side equivalent of tb_boot_serial.cpp's raw mode: after
    the count-load the primary bootstrap reads the rest of the stream with
    ordinary `in` operations on the boot link. `pump()` is called by
    LinkEngine.pump() at every scheduler boundary, so bytes arrive at exactly
    the rate the loader consumes them.
    """

    def __init__(self, engine, data, link=0):
        self.ch = engine.chans[4 + link]     # the link's in channel
        self.data = bytes(data)
        self.pos = 0
        self.acked = 0
        self.ch.peer = self                  # in-channel consume acks us
        engine.host = self

    def got_ack(self):
        """The core consumed a byte (LinkOutAck equivalent in the model)."""
        self.acked += 1

    def pump(self):
        """Deliver one byte if the in channel can accept it; True if it did."""
        if self.pos >= len(self.data):
            return False
        if self.ch.ready or self.ch.evt is not None:
            return False
        self.ch.rx_byte(self.data[self.pos])
        self.pos += 1
        return True

    def remaining(self):
        return len(self.data) - self.pos


def boot_btl(machine, btl, link=0, mem_start=MEM_START):
    """Boot a raw .btl stream (t425.pdf 3.5): byte 0 is the count byte, the
    next `count` bytes are loaded to MemStart by the engine boot receiver, and
    the remainder is streamed to the running primary bootstrap through the
    boot link's in channel. Starts the CPU exactly as `BootReceiver.apply`.

    Returns the StreamHost for the remainder so the caller can observe it.
    """
    btl = bytes(btl)
    if len(btl) < 2:
        raise ValueError('empty .btl')
    count = btl[0]
    if count <= 1:
        raise ValueError(f'.btl first byte must be a count > 1, got {count}')
    primary = btl[1:1 + count]
    for i, b in enumerate(primary):
        machine.mem.w8((mem_start + i) & M32, b)
    machine.Iptr = mem_start & M32
    machine.A = machine.B = 0
    machine.C = link_in_word(link)
    machine._update_wdesc((_align4(mem_start + count)) | 1)
    return StreamHost(machine.engine, btl[1 + count:], link=link)
