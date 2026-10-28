// Independent legacy inline wide rounding decision, before bit selection.
        round_mask = (128'd1 << round_shift) - 1'b1;
        discarded = work_q & round_mask;
        rounded_sig = work_q >> round_shift;
        increment = 1'b0;
        case (round_q)
            2'd0: increment = (discarded > (128'd1 << (round_shift - 1))) ||
                    ((discarded == (128'd1 << (round_shift - 1))) && rounded_sig[0]);
            2'd2: increment = (|discarded) && !sign_q;
            2'd3: increment = (|discarded) && sign_q;
            default: begin end
        endcase
