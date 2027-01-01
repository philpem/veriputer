// Manual four-state regression: calls helpers from the actual RTL modules.
// No generated replacement of the implementation is used for the DUT side.
`default_nettype none
module fp_helper_four_state;
`include "reference.vh"
    t805_fp_convert range_dut (
        .op_i(4'd0), .a_i(64'd0), .source_double_i(1'b0),
        .extended_i(1'b0), .extended_data_i(64'd0),
        .target_double_i(1'b0), .unsigned_i(1'b0), .round_i(2'd0),
        .result_o(), .error_o()
    );
    t805_fp_convert_unguarded range_no_guard (
        .op_i(4'd0), .a_i(64'd0), .source_double_i(1'b0),
        .extended_i(1'b0), .extended_data_i(64'd0),
        .target_double_i(1'b0), .unsigned_i(1'b0), .round_i(2'd0),
        .result_o(), .error_o()
    );
    t805_fp_arith jam_dut (
        .clk_i(1'b0), .rst_i(1'b0), .start_i(1'b0), .op_i(3'd0),
        .a_i(64'd0), .b_i(64'd0), .double_i(1'b0),
        .a_extended_i(1'b0), .b_extended_i(1'b0), .round_i(2'd0),
        .scale_i(13'sd0), .busy_o(), .done_o(), .result_o(),
        .quotient_o(), .overflow_o()
    );
    t805_fp_arith_unguarded jam_no_guard (
        .clk_i(1'b0), .rst_i(1'b0), .start_i(1'b0), .op_i(3'd0),
        .a_i(64'd0), .b_i(64'd0), .double_i(1'b0),
        .a_extended_i(1'b0), .b_extended_i(1'b0), .round_i(2'd0),
        .scale_i(13'sd0), .busy_o(), .done_o(), .result_o(),
        .quotient_o(), .overflow_o()
    );
    reg [63:0] sig;
    reg signed [31:0] exp2;
    reg negative;
    reg signed [31:0] sign_position;
    reg [127:0] value;
    reg signed [14:0] amount;
    integer range_count=0, jam_count=0, range_negative=0, jam_negative=0;
    integer leading_count = 0;
    integer leading128_negative = 0, leading64_negative = 0;
    integer w,n,s,e,b,z,v,a;
    reg [63:0] sig_cases[0:10];
    reg signed [31:0] exp_cases[0:26];
    reg [127:0] value_cases[0:5];
    reg signed [14:0] amount_cases[0:20];
    task check_range;
        reg old_result,new_result;
        begin
            old_result=reference_range(sig,exp2,negative,sign_position);
            new_result=range_dut.datapath.outside_integer(sig,exp2,negative,sign_position);
            if (old_result !== new_result) begin
                $display("RANGE MISMATCH sig=%h exp=%h neg=%b pos=%h old=%b new=%b",
                          sig,exp2,negative,sign_position,old_result,new_result);
                $fatal(1);
            end
            if (old_result !== range_no_guard.datapath.outside_integer(sig,exp2,negative,sign_position))
                range_negative=range_negative+1;
            range_count=range_count+1;
        end
    endtask
    task check_jam;
        reg [127:0] old_result,new_result;
        begin
            old_result=reference_jam(value,amount); new_result=jam_dut.shift_jam(value,amount);
            if (old_result !== new_result) begin
                $display("JAM MISMATCH value=%h amount=%h old=%h new=%h",
                          value,amount,old_result,new_result);
                $fatal(1);
            end
            if (old_result !== jam_no_guard.shift_jam(value,amount)) jam_negative=jam_negative+1;
            jam_count=jam_count+1;
        end
    endtask
    task check_leading;
        input require_negative_mismatch;
        reg [6:0] old128, new128;
        reg [5:0] old64, new64;
        reg mismatch128, mismatch64;
        begin
            old128 = reference_leading128(value);
            new128 = jam_dut.leading_bit128(value);
            old64 = reference_leading64(value[63:0]);
            new64 = range_dut.datapath.leading_bit(value[63:0]);
            if (old128 !== new128)
                $fatal(1, "LEADING128 MISMATCH value=%h old=%h new=%h", value, old128, new128);
            if (old64 !== new64)
                $fatal(1, "LEADING64 MISMATCH value=%h old=%h new=%h", value[63:0], old64, new64);
            mismatch128 = old128 !== jam_no_guard.leading_bit128(value);
            mismatch64 = old64 !== range_no_guard.datapath.leading_bit(value[63:0]);
            if (require_negative_mismatch && !mismatch128)
                $fatal(1, "LEADING128 negative control did not distinguish value=%h", value);
            if (require_negative_mismatch && !mismatch64)
                $fatal(1, "LEADING64 negative control did not distinguish value=%h", value[63:0]);
            if (mismatch128) leading128_negative = leading128_negative + 1;
            if (mismatch64) leading64_negative = leading64_negative + 1;
            leading_count = leading_count + 1;
        end
    endtask
    initial begin
        sig_cases[0]=64'h0000000000000000;
        sig_cases[1]=64'h0000000000000001;
        sig_cases[2]=64'h0000000000000002;
        sig_cases[3]=64'h000000007fffffff;
        sig_cases[4]=64'h0000000080000000;
        sig_cases[5]=64'h0000000080000001;
        sig_cases[6]=64'h7fffffffffffffff;
        sig_cases[7]=64'h8000000000000000;
        sig_cases[8]=64'h8000000000000001;
        sig_cases[9]=64'hfffffffffffffffe;
        sig_cases[10]=64'hffffffffffffffff;
        exp_cases[0]=32'h80000000;
        exp_cases[1]=32'hfffffbce;
        exp_cases[2]=32'hfffffdff;
        exp_cases[3]=32'hfffffe00;
        exp_cases[4]=32'hfffffeff;
        exp_cases[5]=32'hffffff00;
        exp_cases[6]=32'hffffff80;
        exp_cases[7]=32'hffffffbf;
        exp_cases[8]=32'hffffffc0;
        exp_cases[9]=32'hffffffc1;
        exp_cases[10]=32'hffffffdf;
        exp_cases[11]=32'hffffffe0;
        exp_cases[12]=32'hffffffff;
        exp_cases[13]=32'h00000000;
        exp_cases[14]=32'h00000001;
        exp_cases[15]=32'h0000001f;
        exp_cases[16]=32'h00000020;
        exp_cases[17]=32'h0000003f;
        exp_cases[18]=32'h00000040;
        exp_cases[19]=32'h0000007f;
        exp_cases[20]=32'h00000080;
        exp_cases[21]=32'h000000ff;
        exp_cases[22]=32'h00000100;
        exp_cases[23]=32'h000001ff;
        exp_cases[24]=32'h00000200;
        exp_cases[25]=32'h000003cb;
        exp_cases[26]=32'h7fffffff;
        value_cases[0]=128'h00000000000000000000000000000000;
        value_cases[1]=128'h00000000000000000000000000000001;
        value_cases[2]=128'h80000000000000000000000000000000;
        value_cases[3]=128'hffffffffffffffffffffffffffffffff;
        value_cases[4]=128'ha5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5;
        value_cases[5]=128'h3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c;
        amount_cases[0]=15'h4000;
        amount_cases[1]=15'h7c00;
        amount_cases[2]=15'h7f7f;
        amount_cases[3]=15'h7f80;
        amount_cases[4]=15'h7fff;
        amount_cases[5]=15'h0000;
        amount_cases[6]=15'h0001;
        amount_cases[7]=15'h0002;
        amount_cases[8]=15'h0003;
        amount_cases[9]=15'h0007;
        amount_cases[10]=15'h000f;
        amount_cases[11]=15'h001f;
        amount_cases[12]=15'h003f;
        amount_cases[13]=15'h0040;
        amount_cases[14]=15'h0041;
        amount_cases[15]=15'h007e;
        amount_cases[16]=15'h007f;
        amount_cases[17]=15'h0080;
        amount_cases[18]=15'h0081;
        amount_cases[19]=15'h0400;
        amount_cases[20]=15'h3fff;

        // Binary boundaries plus X/Z in each helper input bit. Including
        // known-zero significands and out-of-range exponents checks guards.
        for(w=0;w<2;w=w+1) for(n=0;n<2;n=n+1)
          for(s=0;s<11;s=s+1) for(e=0;e<27;e=e+1) begin
            sign_position=w ? 63 : 31; negative=n; sig=sig_cases[s]; exp2=exp_cases[e];
            check_range();
            if(s<3 || s==10) begin
                for(b=0;b<64;b=b+1) for(z=0;z<2;z=z+1) begin
                    sig=sig_cases[s]; sig[b]=z ? 1'bz : 1'bx; check_range();
                end
                sig=sig_cases[s];
                for(b=0;b<32;b=b+1) for(z=0;z<2;z=z+1) begin
                    exp2=exp_cases[e]; exp2[b]=z ? 1'bz : 1'bx; check_range();
                end
                exp2=exp_cases[e]; negative=1'bx; check_range();
                negative=1'bz; check_range(); negative=n;
                for(b=0;b<32;b=b+1) for(z=0;z<2;z=z+1) begin
                    sign_position=w ? 63 : 31;
                    sign_position[b]=z ? 1'bz : 1'bx; check_range();
                end
            end
          end
        sig=64'bx; exp2=32'bz; negative=1'bx; sign_position=32'bx; check_range();
        sig=64'bz; exp2=32'bx; negative=1'bz; sign_position=32'bz; check_range();
        for(v=0;v<6;v=v+1) for(a=0;a<21;a=a+1) begin
            value=value_cases[v]; amount=amount_cases[a]; check_jam();
            for(b=0;b<128;b=b+1) for(z=0;z<2;z=z+1) begin
                value=value_cases[v]; value[b]=z ? 1'bz : 1'bx; check_jam();
            end
            value=value_cases[v];
            for(b=0;b<15;b=b+1) for(z=0;z<2;z=z+1) begin
                amount=amount_cases[a]; amount[b]=z ? 1'bz : 1'bx; check_jam();
            end
        end
        value=128'bx; amount=15'bz; check_jam();
        value=128'bz; amount=15'bx; check_jam();
        // The references select bit zero when the only higher bits are
        // unknown. These two witnesses must distinguish both unguarded trees.
        value = 128'd1;
        value[127] = 1'bx;
        value[63] = 1'bz;
        check_leading(1'b1);
        value[127] = 1'bz;
        value[63] = 1'bx;
        check_leading(1'b1);

        for (b = 0; b < 128; b = b + 1) begin
            value = 128'd1 << b;
            check_leading(1'b0);
        end
        for (v = 0; v < 6; v = v + 1) begin
            value = value_cases[v];
            check_leading(1'b0);
            for (b = 0; b < 128; b = b + 1) begin
                for (z = 0; z < 2; z = z + 1) begin
                    value = value_cases[v];
                    value[b] = z ? 1'bz : 1'bx;
                    check_leading(1'b0);
                end
            end
        end
        value = {128{1'bx}};
        check_leading(1'b0);
        value = {128{1'bz}};
        check_leading(1'b0);
        if(range_negative==0 || jam_negative==0) $fatal(1,"negative controls were vacuous");
        $display("four-state leading128 PASS vectors=%0d unguarded_mismatches=%0d",
                 leading_count, leading128_negative);
        $display("four-state leading64 PASS vectors=%0d unguarded_mismatches=%0d",
                 leading_count, leading64_negative);
        $display("four-state range PASS vectors=%0d unguarded_mismatches=%0d",range_count,range_negative);
        $display("four-state jam PASS vectors=%0d unguarded_mismatches=%0d",jam_count,jam_negative);
        $finish;
    end
endmodule

`default_nettype wire
