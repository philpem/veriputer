// Independent original full64/guard/sticky extraction.
                rounded = shift_count >= 64 ? 64'd0 : significand >> shift_count;
                guard_bit = shift_count <= 64 ? significand[shift_count-1] : 1'b0;
                sticky_bit = 1'b0;
                for (i = 0; i < 64; i = i + 1)
                    if (i < shift_count-1) sticky_bit = sticky_bit | significand[i];
