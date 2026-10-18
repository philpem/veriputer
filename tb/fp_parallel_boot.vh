// Simulation-only source for genuine count-load boot. ACK is sampled before
// the accepting edge; every CPU/write/FP event is retained, including startup.
reg [7:0] boot_bytes [0:8191];
integer boot_size, boot_index = 0, boot_trace_file, boot_cycle = 0;
reg boot_offer = 0;
wire [7:0] boot_data = boot_bytes[boot_index];
wire boot_ack;
string boot_image_path, boot_trace_path;
reg boot_taken;

integer boot_cpu_trace, boot_memory_trace, boot_commit_index = 0;
integer boot_write_count = 0, boot_boundaries = 0;
integer boot_fp_indices [0:8191];
integer boot_fp_head = 0, boot_fp_tail = 0, boot_complete_index;
reg [31:0] boot_mirror [bit [31:0]];
string boot_writes = "";
task boot_observe_write(input [31:0] address,input [31:0] data,input [3:0] lanes,input bit logical_write,input bit copy_word);
    reg [31:0] old, base;
    integer lane;
    reg [31:0] index;
    reg [7:0] oldbyte,newbyte;
    begin
        base=address&32'hfffffffc;
        index=base;
        if (!boot_mirror.exists(base)) boot_mirror[base]=0;
        old=boot_mirror[index];
        if(lanes==15 && !copy_word)begin
            boot_mirror[index]=data;
            if(logical_write)begin
                boot_writes={boot_writes,$sformatf("%s[%0d,%0d,%0d]",boot_write_count!=0?",":"",address,old,data)};
                boot_write_count=boot_write_count+1;
            end
        end else for(lane=0;lane<4;lane=lane+1)if(lanes[lane])begin
            oldbyte=boot_mirror[index][8*lane +: 8];newbyte=data[8*lane +: 8];
            boot_mirror[index]=(boot_mirror[index]&~(32'hff<<(8*lane)))|({24'b0,newbyte}<<(8*lane));
            if(logical_write)begin
                boot_writes={boot_writes,$sformatf("%s[%0d,%0d,%0d]",boot_write_count!=0?",":"",base+lane,oldbyte,newbyte)};
                boot_write_count=boot_write_count+1;
            end
        end
    end
endtask

task boot_observe;
    begin
    if(!rst)begin
        if(dut.e_we_o)boot_observe_write(dut.e_waddr_o,dut.e_wdata_o,dut.e_wbe_o,0,0);
        if(dut.wr_valid_o)boot_observe_write(dut.wr_addr_o,dut.wr_data_o,dut.wr_be_o,1,dut.wr_copy_word_o);
        if(dut.trace_valid_o)begin
            $fdisplay(boot_cpu_trace,"{\"pc\":%0d,\"fn\":%0d,\"op\":%0d,\"A\":%0d,\"B\":%0d,\"C\":%0d,\"Wptr\":%0d,\"writes\":[%s]}",dut.trace_pc_o,dut.trace_fn_o,dut.trace_op_o,dut.trace_a_o,dut.trace_b_o,dut.trace_c_o,dut.trace_wptr_o,boot_writes);
            $fflush(boot_cpu_trace);boot_commit_index=boot_commit_index+1;boot_writes="";boot_write_count=0;
        end
    end else begin boot_writes="";boot_write_count=0;end
    end
endtask

task tick;
    begin
        #1;
        boot_taken = !rst && boot_offer && boot_ack;
        clk = 1; #1; clk = 0; #1;
        boot_cycle = boot_cycle + 1;
        boot_observe();
        if (rst) begin boot_fp_head=0; boot_fp_tail=0; end
        else begin
            if (dut.fp_trace_valid_o) begin
                if (boot_fp_tail >= 8192) $fatal(1,"FP event queue exhausted");
                boot_fp_indices[boot_fp_tail]=boot_commit_index-1;
                boot_fp_tail=boot_fp_tail+1;
            end
            boot_complete_index=-1;
            if (dut.fp_complete_valid_o) begin
                if (boot_fp_head == boot_fp_tail) $fatal(1,"unowned FP completion");
                boot_complete_index=boot_fp_indices[boot_fp_head];
                boot_fp_head=boot_fp_head+1;
            end
        end
        if (boot_taken) boot_index = boot_index + 1;
        if (boot_index == boot_size) boot_offer = 0;
        if (boot_trace_file) begin
            if (rst) $fdisplay(boot_trace_file,"{\"kind\":\"reset\",\"cycle\":%0d}",boot_cycle);
            if (dut.trace_valid_o)
                $fdisplay(boot_trace_file,"{\"kind\":\"cpu\",\"cycle\":%0d,\"pc\":%0d,\"fn\":%0d,\"op\":%0d,\"a\":%0d,\"b\":%0d,\"c\":%0d,\"wptr\":%0d}",boot_cycle,dut.trace_pc_o,dut.trace_fn_o,dut.trace_op_o,dut.trace_a_o,dut.trace_b_o,dut.trace_c_o,dut.trace_wptr_o);
            if (dut.wr_valid_o)
                $fdisplay(boot_trace_file,"{\"kind\":\"write\",\"cycle\":%0d,\"addr\":%0d,\"data\":%0d,\"be\":%0d}",boot_cycle,dut.wr_addr_o,dut.wr_data_o,dut.wr_be_o);
            if (dut.fp_trace_valid_o || dut.fp_complete_valid_o)
                $fdisplay(boot_trace_file,"{\"kind\":\"fp\",\"cycle\":%0d,\"cpu_index\":%0d,\"complete_index\":%0d,\"issue\":%0d,\"complete\":%0d,\"pc\":%0d,\"op\":%0d,\"complete_pc\":%0d,\"complete_op\":%0d,\"owner_wdesc\":%0d,\"fa\":%0d,\"fb\":%0d,\"fc\":%0d,\"tags\":%0d,\"round\":%0d,\"error\":%0d}",boot_cycle,boot_commit_index-1,boot_complete_index,dut.fp_trace_valid_o,dut.fp_complete_valid_o,dut.trace_pc_o,dut.trace_op_o,dut.fp_complete_pc_o,dut.fp_complete_op_o,dut.fp_trace_wdesc_o,dut.fp_trace_fa_o,dut.fp_trace_fb_o,dut.fp_trace_fc_o,dut.fp_trace_double_o,dut.fp_trace_round_o,dut.fp_trace_error_o);
            $fflush(boot_trace_file);
        end
    end
endtask

task boot_stream;
    integer guard;
    reg loader_seen, body_seen, exit_seen;
    reg [194:0] saved_bank;
    bit [31:0] address;
    integer entries;
    begin
        saved_bank={dut.fp_trace_fa_o,dut.fp_trace_fb_o,dut.fp_trace_fc_o,dut.fp_trace_double_o};
        boot_index = 0; boot_offer = 1; loader_seen = 0; body_seen = 0; exit_seen = 0;
        for (guard = 0; guard < 200000 && !body_seen; guard = guard + 1) begin
            tick();
            if (dut.fp_trace_valid_o || dut.fp_complete_valid_o ||
                {dut.fp_trace_fa_o,dut.fp_trace_fb_o,dut.fp_trace_fc_o,dut.fp_trace_double_o} !== saved_bank)
                $fatal(1,"FP activity or bank change during integer bootstrap");
            if (dut.trace_valid_o && dut.trace_pc_o >= 32'h80000f00 &&
                dut.trace_pc_o < 32'h80000fc0) loader_seen = 1;
            if (loader_seen && dut.trace_valid_o && dut.trace_fn_o == 0 &&
                dut.trace_pc_o >= 32'h80000f00 && dut.trace_pc_o < 32'h80000fc0) begin
                if (dut.trace_a_o || dut.trace_b_o || dut.trace_c_o ||
                    dut.trace_wptr_o != 32'h80001000 ||
                    boot_mirror[32'h80000024] != 32'h80000000 ||
                    boot_mirror[32'h80000028] != 32'h80000000)
                    $fatal(1,"incorrect FP loader exit state");
                exit_seen=1;
            end
            if (loader_seen && dut.trace_valid_o && dut.trace_pc_o == 32'h80000070) begin
                if (!exit_seen || dut.trace_fn_o != 4)
                    $fatal(1,"FP body must start with its unmeasured LDC after verified loader exit");
                body_seen = 1;
            end
        end
        if (!body_seen || boot_index != boot_size)
            $fatal(1,"FP bootstrap did not transfer fully and reach body");
        $fwrite(boot_memory_trace,"{\"boundary\":%0d,\"memory\":{",boot_boundaries);
        entries=0;
        foreach (boot_mirror[address]) begin
            $fwrite(boot_memory_trace,"%s\"%08x\":%0d",entries?",":"",address,boot_mirror[address]);
            entries=entries+1;
        end
        $fdisplay(boot_memory_trace,"}}");$fflush(boot_memory_trace);
        boot_boundaries=boot_boundaries+1;
    end
endtask

task boot_initialise;
    begin
        if (!$value$plusargs("boot_image=%s",boot_image_path) ||
            !$value$plusargs("boot_size=%d",boot_size) ||
            !$value$plusargs("boot_trace=%s",boot_trace_path) ||
            boot_size < 1 || boot_size > 8192) $fatal(1,"missing/invalid FP boot args");
        $readmemh(boot_image_path,boot_bytes,0,boot_size-1);
        boot_trace_file = $fopen(boot_trace_path,"w");
        boot_cpu_trace=$fopen({boot_trace_path,".cpu"},"w");
        boot_memory_trace=$fopen({boot_trace_path,".memory"},"w");
        if (!boot_trace_file || !boot_cpu_trace || !boot_memory_trace)
            $fatal(1,"cannot retain FP boot traces");
        tick(); tick(); rst = 0; hold_init = 0;
        boot_stream();
    end
endtask
