`default_nettype none
module round_four_state;
    reg [127:0] work_q;
    reg double_q,sign_q;
    reg [1:0] round_q;
    wire equivalent,mutant_equivalent,unguarded_equivalent;
    round_miter dut(work_q,double_q,round_q,sign_q,equivalent);
    round_mutant mutant(work_q,double_q,round_q,sign_q,mutant_equivalent);
    round_unguarded no_guard(work_q,double_q,round_q,sign_q,unguarded_equivalent);
    reg [127:0] values[0:20];reg bits4[0:3];
    integer v,p,s,r0,r1,b,z,mode,pattern;
    integer count=0,binary_count=0,unknown_count=0,mutant_count=0,unguarded_count=0;
    task check;
        begin
            #1;
            count=count+1;
            if((^{work_q,double_q,round_q,sign_q})===1'bx)unknown_count=unknown_count+1;else binary_count=binary_count+1;
            if(dut.old_increment !== dut.new_increment)begin
                $display("ROUND MISMATCH work=%h double=%b mode=%b sign=%b old=%b new=%b",work_q,double_q,round_q,sign_q,dut.old_increment,dut.new_increment);$fatal(1);
            end
            if(dut.old_increment !== mutant.new_increment)mutant_count=mutant_count+1;
            if(dut.old_increment !== no_guard.new_increment)unguarded_count=unguarded_count+1;
        end
    endtask
    initial begin
        bits4[0]=0;bits4[1]=1;bits4[2]=1'bx;bits4[3]=1'bz;
        values[0]=0;values[1]=1;values[2]=2;values[3]=3;values[4]=4;values[5]=5;
        values[6]=7;values[7]=8;values[8]=12;values[9]=13;
        values[10]=128'h7fffffff;values[11]=128'h80000000;values[12]=128'h80000001;
        values[13]=128'hffffffff;values[14]=128'h100000000;values[15]=128'h180000000;
        values[16]=128'h180000001;values[17]=128'h1ffffffff;
        values[18]=128'h80000000000000000000000000000000;
        values[19]=128'hffffffffffffffffffffffffffffffff;
        values[20]=128'h7fffffffffffffffffffffffffffffff;
        for(v=0;v<21;v=v+1)for(p=0;p<4;p=p+1)for(s=0;s<4;s=s+1)
          for(r0=0;r0<4;r0=r0+1)for(r1=0;r1<4;r1=r1+1)begin
            work_q=values[v];double_q=bits4[p];sign_q=bits4[s];round_q={bits4[r1],bits4[r0]};check();
          end
        for(pattern=0;pattern<5;pattern=pattern+1)for(b=0;b<128;b=b+1)for(z=0;z<2;z=z+1)
          for(p=0;p<2;p=p+1)for(s=0;s<2;s=s+1)for(mode=0;mode<4;mode=mode+1)begin
            work_q=values[pattern==0?0:pattern==1?4:pattern==2?8:pattern==3?15:19];
            work_q[b]=z?1'bz:1'bx;double_q=p;sign_q=s;round_q=mode;check();
          end
        work_q=128'bx;double_q=1'bx;sign_q=1'bz;round_q=2'bxz;check();
        work_q=128'bz;double_q=1'bz;sign_q=1'bx;round_q=2'bzx;check();
        if(mutant_count==0||unguarded_count==0)$fatal(1,"negative controls vacuous");
        $display("round four-state PASS vectors=%0d binary=%0d unknown=%0d mutant=%0d unguarded=%0d",count,binary_count,unknown_count,mutant_count,unguarded_count);$finish;
    end
endmodule
`default_nettype wire
