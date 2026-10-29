#!/usr/bin/env python3
"""serial_link.py - bit-level golden model of the Phase 4c link_serial RTL.

This is the independent oracle for rtl/t425/links/link_serial.v: a cycle-accurate
model of the Inmos link serializer at bit resolution. It is deliberately
written from the *wire-protocol contract* (frame layout, ack/backpressure
rules, per-token resync, parameterised bit rate and oversampling) rather than
by copying the RTL, so a bit-for-bit trace diff against the RTL is meaningful.

Wire protocol (t425.pdf section 7): the quiescent line is low; a byte is a
high start bit, a one marker bit, eight data bits (LSB first) and a low stop
bit; an acknowledge is a high start bit followed by a zero bit.
  idle       = 0
  DATA frame = start 1, marker 1, d0..d7 (LSB first), stop 0   (11 bits)
  ACK  frame = start 1, marker 0, stop 0                        ( 3 bits)
The marker bit selects the frame length; the data bits are sent unmodified.

Timing contract shared with the RTL:
  CLKS_PER_BIT reference cycles per bit; OVERSAMPLE samples per bit (must
  divide). The receiver synchronises the input before rising-edge detection
  and uses a three-sample majority when OV >= 3.
  Three-sample offsets from the synchronised start are HALF-STEP, HALF,
  HALF+STEP, keeping the complete window inside each bit. The single-sample
  path retains its original first-sample counter value HALF-2.
  TX divides the reference clock by CLKS_PER_BIT. Backpressure:
  - TX waits for the ACK frame for the byte just sent before par_tx_ack_o.
  - RX holds par_rx_valid_o until par_rx_ack_i, then emits the ACK frame.

The `step()` function uses the same nonblocking semantics as the RTL: it
returns outputs derived from the pre-edge state, then advances the state.
"""

S_SYNC = 2


class LinkSerial:
    def __init__(self, clks_per_bit=4, oversample=4):
        self.C = int(clks_per_bit)
        self.OV = int(oversample)
        if not 2 * S_SYNC <= self.C <= 5041:
            raise ValueError('CLKS_PER_BIT must be 4..5041 (16-bit timing)')
        if not 1 <= self.OV <= self.C or self.C % self.OV != 0:
            raise ValueError('OVERSAMPLE must be positive and divide CLKS_PER_BIT')
        self.HALF = self.C // 2
        self.STEP = self.C // self.OV
        self.NSUM = 3 if self.OV >= 3 else 1
        # The counter starts one edge after start detection. Centre the
        # majority on HALF, leaving time to recognise an adjacent token.
        self.BASE0 = (self.HALF - self.STEP - 1 if self.NSUM == 3
                      else self.HALF - S_SYNC)
        self.NSTEP = (self.NSUM - 1) * self.STEP
        self.TOUT = 13 * self.C
        self.NSM1 = 2 if self.NSUM == 3 else 0
        self.reset()

    def reset(self):
        # output engine
        self.oc_state = 0          # 0 idle, 1 data, 2 ack
        self.oc_bit = 0
        self.oc_cnt = 0
        self.oc_dshift = 0        # {stop, d7..d0, marker=1, start=1}
        self.oc_ashift = 0        # {stop=0, marker=0, start=1}
        # tx fsm: 0 idle, 1 send, 2 wait
        self.tx_state = 0
        self.tx_data = 0
        self.tx_ack = 0
        # rx fsm: 0 idle, 1 recv, 3 resync (byte held independently)
        self.rx_state = 0
        self.rx_type = 0          # 0 none, 1 data, 2 ack
        self.rx_bitidx = 0
        self.rx_frame = 0
        self.rx_t = 0
        self.rx_next = 0
        self.rx_sacc = 0
        self.rx_scnt = 0
        self.rs_cnt = 0
        self.ack_pending = 0
        self.rx_ack_eligible = 0
        self.ack_flag = 0
        self.rx_d = 0
        self.rx_valid = 0
        # input synchroniser (line idles low)
        self.sync_r = [0, 0, 0]
        self.ser_s_d = 0

    # ------------------------------------------------------------------
    def step(self, si, tv, td, ra):
        """Apply one reference-clock cycle.

        Inputs: ser_in (0/1), par_tx_valid, par_tx_d, par_rx_ack.
        Returns dict with ser_out, par_tx_ack, par_rx_valid, par_rx_d.
        """
        ser_s = self.sync_r[2]
        # combinational serial output (idle low)
        if self.oc_state == 0:
            so = 0
        elif self.oc_state == 1:
            so = (self.oc_dshift >> self.oc_bit) & 1
        else:
            so = (self.oc_ashift >> self.oc_bit) & 1

        # outputs from pre-edge (registered) state
        out = dict(so=so, ta=self.tx_ack, rv=self.rx_valid, rd=self.rx_d)

        rise_edge = 1 if ((not self.ser_s_d) and ser_s) else 0

        # capture-samples expression, using the pre-edge ser_s
        sacc_n = ((self.rx_sacc & 0x3) << 1) | ser_s
        if self.NSUM == 3:
            samp_bit = ((sacc_n & 1) & ((sacc_n >> 1) & 1)) | \
                       (((sacc_n >> 1) & 1) & ((sacc_n >> 2) & 1)) | \
                       ((sacc_n & 1) & ((sacc_n >> 2) & 1))
        else:
            samp_bit = sacc_n & 1

        # ---- next-state accumulators --------------------------------
        n = {}
        n['ta'] = 0
        n['rv'] = self.rx_valid
        n['rd'] = self.rx_d

        # ---- output engine ------------------------------------------
        oc_state = self.oc_state
        oc_bit = self.oc_bit
        oc_cnt = self.oc_cnt
        oc_dshift = self.oc_dshift
        oc_ashift = self.oc_ashift
        tx_state = self.tx_state
        ack_pending = self.ack_pending

        if oc_state == 0:                       # OC_IDLE
            if self.ack_pending:
                oc_ashift = 0b001
                oc_bit = 0
                oc_cnt = 0
                oc_state = 2
            elif tx_state == 1:                 # TX_SEND
                oc_dshift = ((0 << 10) | (self.tx_data << 2) |
                             (1 << 1) | 1)      # stop, data, marker, start
                oc_bit = 0
                oc_cnt = 0
                oc_state = 1
        elif oc_state == 1:                     # OC_DATA
            if oc_cnt == self.C - 1:
                oc_cnt = 0
                if oc_bit == 10:
                    oc_state = 0
                    tx_state = 2                # TX_WAIT
                else:
                    oc_bit += 1
            else:
                oc_cnt += 1
        elif oc_state == 2:                     # OC_ACK
            if oc_cnt == self.C - 1:
                oc_cnt = 0
                if oc_bit == 2:
                    oc_state = 0
                    ack_pending = 0
                else:
                    oc_bit += 1
            else:
                oc_cnt += 1

        if self.rx_valid and ra:
            n['rv'] = 0
            ack_pending = 1

        # ---- TX handshake fsm ---------------------------------------
        if self.tx_state == 0:                  # TX_IDLE
            if tv and not self.tx_ack:
                n['tx_data'] = td & 0xFF
                tx_state = 1
            else:
                n['tx_data'] = self.tx_data
        elif self.tx_state == 1:                # TX_SEND
            n['tx_data'] = self.tx_data
        else:                                   # TX_WAIT
            n['tx_data'] = self.tx_data
            if self.ack_flag:
                n['ta'] = 1
                ack_pending = ack_pending       # unchanged
                n['ack_flag'] = 0
                tx_state = 0
        if 'ack_flag' not in n:
            n['ack_flag'] = self.ack_flag

        # ---- receiver fsm -------------------------------------------
        rx_state = self.rx_state
        rx_type = self.rx_type
        rx_bitidx = self.rx_bitidx
        rx_frame = self.rx_frame
        rx_t = self.rx_t
        rx_next = self.rx_next
        rx_sacc = self.rx_sacc
        rx_scnt = self.rx_scnt
        rs_cnt = self.rs_cnt

        rx_ack_eligible = self.rx_ack_eligible
        if rx_state == 0:                       # RX_IDLE
            rx_t = 0
            rx_next = self.BASE0
            rx_scnt = 0
            if rise_edge:
                rx_ack_eligible = (not self.ack_flag and
                                   (self.oc_state == 1 or self.tx_state == 2))
                rx_state = 1
                rx_bitidx = 0
                rx_type = 0
                rx_frame = 0
                rx_sacc = 0
        elif rx_state == 1:                     # RX_RECV
            cur_t = rx_t                        # RTL compares the pre-edge value
            rx_t += 1
            if cur_t > self.TOUT:
                rx_state = 3
            elif cur_t == rx_next:
                rx_sacc = sacc_n
                if self.rx_scnt == self.NSM1:
                    rx_scnt = 0
                    rx_next = rx_next + self.C - self.NSTEP
                    if self.rx_bitidx == 0:
                        if samp_bit != 1:
                            rx_state = 3
                        else:
                            rx_bitidx = 1
                    elif self.rx_bitidx == 1:
                        rx_frame |= (samp_bit << 1)
                        rx_type = 1 if samp_bit else 2
                        rx_bitidx = 2
                    else:
                        rx_frame |= (samp_bit << self.rx_bitidx)
                        last = 10 if self.rx_type == 1 else 2
                        if self.rx_bitidx == last:
                            if samp_bit != 0:
                                rx_state = 3        # bad stop bit
                            elif self.rx_type == 1:
                                if self.ack_pending or self.rx_valid:
                                    rx_state = 3    # overrun: discard
                                else:
                                    n['rd'] = (rx_frame >> 2) & 0xFF
                                    n['rv'] = 1
                                    rx_state = 0
                            else:
                                if (rx_ack_eligible and not self.ack_flag and
                                        (self.oc_state == 1 or self.tx_state == 2)):
                                    n['ack_flag'] = 1
                                rx_state = 0
                        else:
                            rx_bitidx += 1
                else:
                    rx_scnt += 1
                    rx_next = rx_next + self.STEP
        else:                                   # RX_RESYNC
            if ser_s:
                rs_cnt = 0
            elif rs_cnt == self.C - 1:
                rs_cnt = 0
                rx_state = 0
            else:
                rs_cnt += 1

        # ---- synchroniser -------------------------------------------
        self.sync_r = [1 if si else 0, self.sync_r[0], self.sync_r[1]]
        self.ser_s_d = ser_s

        # ---- commit -------------------------------------------------
        self.oc_state = oc_state
        self.oc_bit = oc_bit
        self.oc_cnt = oc_cnt
        self.oc_dshift = oc_dshift
        self.oc_ashift = oc_ashift
        self.tx_state = tx_state
        self.ack_pending = ack_pending
        self.rx_state = rx_state
        self.rx_type = rx_type
        self.rx_bitidx = rx_bitidx
        self.rx_frame = rx_frame
        self.rx_t = rx_t
        self.rx_next = rx_next
        self.rx_sacc = rx_sacc
        self.rx_scnt = rx_scnt
        self.rs_cnt = rs_cnt
        self.tx_ack = n['ta']
        self.rx_valid = n['rv']
        self.rx_d = n['rd']
        if 'tx_data' in n:
            self.tx_data = n['tx_data']
        self.rx_ack_eligible = rx_ack_eligible
        self.ack_flag = n['ack_flag']

        return out


# ----------------------------------------------------------------------
def data_frame_bits(byte):
    """Return the 11 wire bits of a DATA frame for `byte` (LSB first)."""
    bits = [1, 1]
    for i in range(8):
        bits.append((byte >> i) & 1)
    bits.append(0)
    return bits


def ack_frame_bits():
    """Return the 3 wire bits of an ACK frame."""
    return [1, 0, 0]
