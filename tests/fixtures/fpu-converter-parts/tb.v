`default_nettype none
module four_state_tb;
    reg [63:0] value;reg signed [31:0] amount;
    wire equivalent,boundary_equivalent,offset_equivalent,unguarded_equivalent;
    parts_miter dut(value,amount,equivalent);
    boundary_mutant boundary(value,amount,boundary_equivalent);
    offset_mutant offset(value,amount,offset_equivalent);
    parts_unguarded no_guard(value,amount,unguarded_equivalent);
    reg [63:0] values[0:8];reg signed [31:0] amounts[0:20];
    integer v,a,b,z;
    integer count=0,positive_binary=0,nonpositive_binary=0,unknown=0,boundary_count=0,offset_count=0,unguarded_count=0;
    task check;
        begin
            #1;count=count+1;
            if((^{value,amount})===1'bx)unknown=unknown+1;
            else if(amount>0)positive_binary=positive_binary+1;else nonpositive_binary=nonpositive_binary+1;
            if(dut.old_parts !== dut.new_parts)begin
                $display("PARTS mismatch value=%h amount=%h old=%h new=%h",value,amount,dut.old_parts,dut.new_parts);$fatal(1);
            end
            if(dut.old_parts !== boundary.new_parts)boundary_count=boundary_count+1;
            if(dut.old_parts !== offset.new_parts)offset_count=offset_count+1;
            if(dut.old_parts !== no_guard.new_parts)unguarded_count=unguarded_count+1;
        end
    endtask
    initial begin
        values[0]=0;values[1]=1;values[2]=2;values[3]=3;values[4]=64'hffffffffffffffff;
        values[5]=64'h8000000000000000;values[6]=64'h7fffffffffffffff;
        values[7]=64'ha5a5a5a5a5a5a5a5;values[8]=64'h3c3c3c3c3c3c3c3c;
        amounts[0]=32'h80000000;amounts[1]=-1074;amounts[2]=-64;amounts[3]=-1;amounts[4]=0;
        amounts[5]=1;amounts[6]=2;amounts[7]=3;amounts[8]=7;amounts[9]=31;
        amounts[10]=32;amounts[11]=33;amounts[12]=62;amounts[13]=63;amounts[14]=64;
        amounts[15]=65;amounts[16]=66;amounts[17]=127;amounts[18]=128;amounts[19]=1074;amounts[20]=32'h7fffffff;
        for(v=0;v<9;v=v+1)for(a=0;a<21;a=a+1)begin
            value=values[v];amount=amounts[a];check();
            for(b=0;b<64;b=b+1)for(z=0;z<2;z=z+1)begin value=values[v];value[b]=z?1'bz:1'bx;check();end
            value=values[v];
            for(b=0;b<32;b=b+1)for(z=0;z<2;z=z+1)begin amount=amounts[a];amount[b]=z?1'bz:1'bx;check();end
        end
        value=64'bx;amount=32'bz;check();value=64'bz;amount=32'bx;check();
        if(boundary_count==0||offset_count==0||unguarded_count==0)$fatal(1,"negative controls vacuous");
        $display("converter parts XZ PASS vectors=%0d positive_binary=%0d nonpositive_sim=%0d unknown=%0d boundary=%0d offset=%0d unguarded=%0d",count,positive_binary,nonpositive_binary,unknown,boundary_count,offset_count,unguarded_count);$finish;
    end
endmodule
`default_nettype wire
