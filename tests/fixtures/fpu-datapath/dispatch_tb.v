`default_nettype none
module dispatch_four_state;
    reg [127:0] aligned_a,aligned_b;
    reg sign_a_q,sign_b_q;
    reg [1:0] round_q;
    reg signed [14:0] exp_a_q,exp_b_q;
    wire equivalent,negative_equivalent;
    dispatch_miter dut(aligned_a,aligned_b,sign_a_q,sign_b_q,round_q,exp_a_q,exp_b_q,equivalent);
    dispatch_mutant bad(aligned_a,aligned_b,sign_a_q,sign_b_q,round_q,exp_a_q,exp_b_q,negative_equivalent);
    reg [127:0] values[0:8];reg signs[0:3];
    integer a,b,sa,sb,r,field,bitnum,z,pattern;
    integer count=0,binary_count=0,unknown_count=0,negative_count=0;
    task check;
        begin
            #1;
            count=count+1;
            if ((^{aligned_a,aligned_b,sign_a_q,sign_b_q,round_q,exp_a_q,exp_b_q})===1'bx)
                unknown_count=unknown_count+1;
            else binary_count=binary_count+1;
            if ((dut.old_work !== dut.new_work)||(dut.old_sign !== dut.new_sign)||(dut.old_exp !== dut.new_exp))begin
                $display("DISPATCH MISMATCH A=%h B=%h signs=%b%b round=%b exps=%h/%h old=%h/%b/%h new=%h/%b/%h",aligned_a,aligned_b,sign_a_q,sign_b_q,round_q,exp_a_q,exp_b_q,dut.old_work,dut.old_sign,dut.old_exp,dut.new_work,dut.new_sign,dut.new_exp);
                $fatal(1);
            end
            if((dut.old_work !== bad.new_work)||(dut.old_sign !== bad.new_sign)||(dut.old_exp !== bad.new_exp))negative_count=negative_count+1;
        end
    endtask
    initial begin
        values[0]=0;values[1]=1;values[2]=2;
        values[3]=128'h007fffffffffffff;values[4]=128'h0080000000000000;values[5]=128'h0080000000000001;
        values[6]=128'hffffffffffffffffffffffffffffffff;
        values[7]=128'h80000000000000000000000000000000;
        values[8]=128'h7fffffffffffffffffffffffffffffff;
        signs[0]=0;signs[1]=1;signs[2]=1'bx;signs[3]=1'bz;
        exp_a_q=-15'sd1074;exp_b_q=15'sd1023;
        for(a=0;a<9;a=a+1)for(b=0;b<9;b=b+1)
          for(sa=0;sa<4;sa=sa+1)for(sb=0;sb<4;sb=sb+1)for(r=0;r<4;r=r+1)begin
            aligned_a=values[a];aligned_b=values[b];sign_a_q=signs[sa];sign_b_q=signs[sb];round_q=r;check();
          end
        // Every aligned-data bit receives X and Z with equal and unequal
        // magnitudes, all four-state captured-sign choices and all modes.
        for(pattern=0;pattern<3;pattern=pattern+1)for(field=0;field<2;field=field+1)
          for(bitnum=0;bitnum<128;bitnum=bitnum+1)for(z=0;z<2;z=z+1)
          for(sa=0;sa<4;sa=sa+1)for(sb=0;sb<4;sb=sb+1)for(r=0;r<4;r=r+1)begin
            aligned_a=values[pattern==0?0:pattern==1?6:4];
            aligned_b=values[pattern==0?0:pattern==1?6:5];
            sign_a_q=signs[sa];sign_b_q=signs[sb];round_q=r;
            if(field==0)aligned_a[bitnum]=z?1'bz:1'bx;else aligned_b[bitnum]=z?1'bz:1'bx;
            check();
          end
        for(a=0;a<9;a=a+1)for(b=0;b<9;b=b+1)for(sa=0;sa<2;sa=sa+1)for(sb=0;sb<2;sb=sb+1)
          for(r=0;r<4;r=r+1)for(bitnum=0;bitnum<2;bitnum=bitnum+1)for(z=0;z<2;z=z+1)begin
            aligned_a=values[a];aligned_b=values[b];sign_a_q=sa;sign_b_q=sb;round_q=r;round_q[bitnum]=z?1'bz:1'bx;check();
          end
        for(field=0;field<2;field=field+1)for(bitnum=0;bitnum<15;bitnum=bitnum+1)for(z=0;z<2;z=z+1)begin
            aligned_a=1;aligned_b=2;sign_a_q=0;sign_b_q=1;round_q=0;exp_a_q=-15'sd1074;exp_b_q=15'sd1023;
            if(field==0)exp_a_q[bitnum]=z?1'bz:1'bx;else exp_b_q[bitnum]=z?1'bz:1'bx;check();
          end
        aligned_a=128'bx;aligned_b=128'bz;sign_a_q=1'bx;sign_b_q=1'bz;round_q=2'bxz;exp_a_q=15'bx;exp_b_q=15'bz;check();
        if(negative_count==0)$fatal(1,"negative mutation vacuous");
        $display("Dispatch four-state PASS vectors=%0d binary=%0d unknown=%0d mutation_mismatches=%0d",count,binary_count,unknown_count,negative_count);
        $finish;
    end
endmodule
`default_nettype wire
