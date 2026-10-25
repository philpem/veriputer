// Independent legacy Dispatch arithmetic, before shared carry selection.
                            old_exp = ((exp_a_q > exp_b_q) ? exp_a_q : exp_b_q) - 15'sd55;
                            if (sign_a_q == sign_b_q) begin
                                old_work = aligned_a + aligned_b;
                                old_sign = sign_a_q;
                            end else if (aligned_a > aligned_b) begin
                                old_work = aligned_a - aligned_b;
                                old_sign = sign_a_q;
                            end else begin
                                old_work = aligned_b - aligned_a;
                                old_sign = (aligned_a == aligned_b) ? (round_q == 3) : sign_b_q;
                            end
