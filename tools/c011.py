#!/usr/bin/env python3
"""c011.py - cycle-accurate golden model of the IMS C011/C012 adaptor.

Independent oracle for rtl/adapters/c011_mode1.v and rtl/adapters/c011_mode2.v (the
parallel front ends of the C011/C012 clone, Phase 5). It is written from the
behavioural contract in c011.pdf rather than by copying the RTL, so a
cycle-for-cycle diff against the RTL is meaningful.

Scope: the parallel front end only. The Inmos bit-serial engine is the Phase
4c `link_serial` serializer, verified separately by tools/serial_link.py; the
front end talks to it over the same six-signal parallel link lane that
link_serial exposes (valid/data/ack per direction). The front-end golden
therefore takes the lane as inputs and outputs, exactly as the RTL front-end
module does.

Both `step()` methods use the same non-blocking semantics as the RTL: outputs
are derived from the pre-edge state, then the state is advanced. This matches
the Verilator harness, which samples outputs before the posedge.

References (c011.pdf):
  Mode 1 input port  - section 5.1, table 5.1, figure 5.1
  Mode 1 output port - section 5.2, table 5.2, figure 5.2
  Mode 2 registers   - section 6.4, table 6.1
  Input status       - section 6.4.2, figure 6.3
  Output status      - section 6.4.4, figure 6.4
  InputInt/OutputInt - sections 6.5/6.6
  Reset              - section 3.5
"""


class C011Mode1:
    """Mode 1 peripheral front end (c011.pdf section 5)."""

    # input-port FSM
    II_IDLE, II_SEND, II_ACK = 0, 1, 2
    # output-port FSM
    QO_IDLE, QO_WAIT, QO_DONE = 0, 1, 2

    def __init__(self):
        self.reset()

    def reset(self):
        self.ii_state = self.II_IDLE
        self.iack = 0
        self.tx_d = 0
        self.tx_valid = 0
        self.qo_state = self.QO_IDLE
        self.q_data = 0
        self.qvalid = 0
        self.rx_ack = 0
        self.lrv_d = 0

    def step(self, ivalid, id_, qack, ltack, lrv, lrd):
        """Apply one clock. Inputs are the peripheral port (IValid, I0-7,
        QAck) and the link lane (lnk_tx_ack, lnk_rx_valid, lnk_rx_d).
        Returns the pre-edge outputs."""
        out = dict(iack=self.iack, q_d=self.q_data, qvalid=self.qvalid,
                   tx_d=self.tx_d, tx_valid=self.tx_valid, rx_ack=self.rx_ack)

        n_tx_valid = 0
        n_tx_d = self.tx_d
        n_iack = self.iack
        ii = self.ii_state
        if ii == self.II_IDLE:
            if ivalid:
                n_tx_d = id_ & 0xFF
                n_tx_valid = 1
                ii = self.II_SEND
        elif ii == self.II_SEND:
            if ltack:
                n_iack = 1
                ii = self.II_ACK
        else:                                   # II_ACK
            if not ivalid:
                n_iack = 0
                ii = self.II_IDLE

        n_rx_ack = 0
        n_qvalid = self.qvalid
        n_q_data = self.q_data
        qo = self.qo_state
        lrv_rise = 1 if (lrv and not self.lrv_d) else 0
        if qo == self.QO_IDLE:
            if lrv_rise:
                n_q_data = lrd & 0xFF
                n_qvalid = 1
                qo = self.QO_WAIT
        elif qo == self.QO_WAIT:
            if qack:
                n_rx_ack = 1
                n_qvalid = 0
                qo = self.QO_DONE
        else:                                   # QO_DONE
            if lrv_rise:
                # A new DATA byte may arrive while QAck is still high: the
                # output buffer is overwritten (c011.pdf section 5.2, table
                # 5.2 note 4 / figure 5.2), so latch and re-present it rather
                # than dropping it unacknowledged.
                n_q_data = lrd & 0xFF
                n_qvalid = 1
                qo = self.QO_WAIT
            elif not qack:
                qo = self.QO_IDLE

        self.ii_state = ii
        self.iack = n_iack
        self.tx_d = n_tx_d
        self.tx_valid = n_tx_valid
        self.qo_state = qo
        self.q_data = n_q_data
        self.qvalid = n_qvalid
        self.rx_ack = n_rx_ack
        self.lrv_d = 1 if lrv else 0
        return out


class C011Mode2:
    """Mode 2 bus front end (c011.pdf section 6); also the C012 register set."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.in_data = 0
        self.data_present = 0
        self.in_ie = 0
        self.out_ready = 1          # set high by Reset (section 3.5/6.4.4)
        self.out_ie = 0
        self.tx_d = 0
        self.tx_valid = 0
        self.rx_ack = 0
        self.rs_lat = 0
        self.rw_lat = 0
        self.cs_n_d = 1
        self.lrv_d = 0

    def _read(self, cs_n, rw_lat, rs_lat):
        """Combinational D0-7 read path (section 6.1). Returns (d_o, d_oe)."""
        if not cs_n and rw_lat:
            if rs_lat == 0:
                return self.in_data, 1
            if rs_lat == 2:
                return (self.in_ie << 1) | self.data_present, 1
            if rs_lat == 3:
                return (self.out_ie << 1) | self.out_ready, 1
        return 0, 0                  # unselected, write, or Invalid read -> Z

    def step(self, di, rs, rnotw, cs_n, ltack, lrv, lrd):
        """Apply one clock. Inputs: bus (D0-7, RS0-1, RnotW, notCS) and the
        link lane (lnk_tx_ack, lnk_rx_valid, lnk_rx_d). Returns pre-edge
        outputs."""
        d_o, d_oe = self._read(cs_n, self.rw_lat, self.rs_lat)
        out = dict(d_o=d_o, d_oe=d_oe,
                   input_int=self.data_present & self.in_ie,
                   output_int=self.out_ready & self.out_ie,
                   tx_d=self.tx_d, tx_valid=self.tx_valid, rx_ack=self.rx_ack)

        cs_fall = 1 if (self.cs_n_d and not cs_n) else 0
        cs_rise = 1 if ((not self.cs_n_d) and cs_n) else 0

        n = {}
        n['in_data'] = self.in_data
        n['data_present'] = self.data_present
        n['in_ie'] = self.in_ie
        n['out_ready'] = self.out_ready
        n['out_ie'] = self.out_ie
        n['tx_d'] = self.tx_d
        n['tx_valid'] = 0
        n['rx_ack'] = 0
        n['rs_lat'] = self.rs_lat
        n['rw_lat'] = self.rw_lat

        # link receive into a free buffer (section 6.4.1/6.7)
        if lrv and not self.lrv_d:
            n['in_data'] = lrd & 0xFF
            n['data_present'] = 1
        # transmit complete: acknowledge received (section 6.4.4)
        if ltack:
            n['out_ready'] = 1
        # read of the input data register: clear flag, send ack (6.7)
        if cs_fall and rnotw and rs == 0 and self.data_present:
            n['data_present'] = 0
            n['rx_ack'] = 1
        # write on the rising edge of notCS (section 6.2)
        if cs_rise and not self.rw_lat:
            if self.rs_lat == 1:                # write data
                n['tx_d'] = di & 0xFF
                n['tx_valid'] = 1
                n['out_ready'] = 0
            elif self.rs_lat == 2:              # write input status
                n['in_ie'] = (di >> 1) & 1
            elif self.rs_lat == 3:              # write output status
                n['out_ie'] = (di >> 1) & 1
        # latch the selects on the falling edge (section 6.4)
        if cs_fall:
            n['rs_lat'] = rs & 3
            n['rw_lat'] = 1 if rnotw else 0

        for k, v in n.items():
            setattr(self, k, v)
        self.cs_n_d = 1 if cs_n else 0
        self.lrv_d = 1 if lrv else 0
        return out
