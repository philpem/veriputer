// Exercise the public memory protocol; expected data comes from transactions,
// never from the implementation's storage or private arbitration registers.
// Separately check that the read-only simulation inspector reports the same
// transaction-derived values, for either physical storage representation.
module mem_core_protocol_case #(parameter integer Words = 29)(output reg done = 0);
    reg clk = 0, rst = 0;
    reg [31:0] aa = 0, ad = 0, ba = 0, bd = 0, fa = 0;
    reg ar = 0, af = 0, aw = 0, ax = 0, br = 0, bw = 0, fr = 0;
    reg [3:0] abe = 0, bbe = 0;
    wire aq, bq, fq;
    wire [31:0] ao, bo, fo;
    reg [31:0] last_a = 0, last_b = 0;
    reg [31:0] word_zero = 0, word_last = 0;
    integer lane_mask;
    localparam [31:0] First = 32'h80000000;
    localparam [31:0] Last = First + 4*(Words-1);

    mem_core #(.INT_RAM_WORDS(Words)) dut (
        .clk_i(clk), .rst_i(rst),
        .cpu_ram_addr_i(aa), .cpu_ram_re_i(ar), .cpu_ram_fre_i(af),
        .cpu_ram_we_i(aw), .cpu_ram_fwe_i(ax), .cpu_ram_be_i(abe),
        .cpu_ram_wdata_i(ad), .cpu_ram_ready_o(aq), .cpu_ram_rdata_o(ao),
        .eng_mem_addr_i(ba), .eng_mem_req_i(br), .eng_mem_wr_i(bw),
        .eng_mem_wbe_i(bbe), .eng_mem_wdata_i(bd),
        .eng_mem_ready_o(bq), .eng_mem_rdata_o(bo),
        .fetch_addr_i(fa), .fetch_re_i(fr),
        .fetch_ready_o(fq), .fetch_rdata_o(fo)
    );

    function [31:0] masked;
        input [31:0] before_value, value;
        input [3:0] enables;
        integer n;
        begin
            masked = before_value;
            for (n = 0; n < 4; n = n + 1)
                if (enables[n]) masked[n*8 +: 8] = value[n*8 +: 8];
        end
    endfunction

    task clear;
        begin ar=0; af=0; aw=0; ax=0; br=0; bw=0; fr=0; end
    endtask

    task step;
        input new_a, new_b;
        input [31:0] expect_a, expect_b;
        input expect_aq, expect_bq, expect_fq;
        begin
            #1; clk=1; #1; clk=0; #1;
            if (new_a) last_a=expect_a;
            if (new_b) last_b=expect_b;
            // Skip the two uninitialised output registers until first reads.
            if (a_known && ao !== last_a)
                $fatal(1,"words%0d A data/hold got%h expected%h",Words,ao,last_a);
            if (b_known && (bo !== last_b || fo !== last_b))
                $fatal(1,"words%0d B data/hold got%h/%h expected%h",Words,bo,fo,last_b);
            if (aq !== expect_aq || bq !== expect_bq || fq !== expect_fq)
                $fatal(1,"words%0d ready got%b%b%b expected%b%b%b",Words,aq,bq,fq,
                       expect_aq,expect_bq,expect_fq);
        end
    endtask
    reg a_known=0, b_known=0;

    task idle;
        begin clear(); step(0,0,0,0,0,0,0); end
    endtask

    task read_a;
        input [31:0] address, expected;
        begin
            clear(); aa=address; af=1; a_known=1;
            step(1,0,expected,0,0,0,0);
            if (dut.peek_word((address-First)>>2) !== expected)
                $fatal(1,"words%0d A inspector data mismatch at%h",Words,address);
            idle();
        end
    endtask

    task read_b;
        input [31:0] address, expected;
        begin
            clear(); ba=address; br=1; b_known=1;
            step(0,1,0,expected,0,1,0);
            if (dut.peek_word((address-First)>>2) !== expected)
                $fatal(1,"words%0d B inspector data mismatch at%h",Words,address);
            idle();
        end
    endtask

    initial begin
        rst=1; step(0,0,0,0,0,0,0); rst=0;
        read_a(First,0); read_b(Last,0);

        // Every byte-enable combination on each physical write port. Each
        // write must preserve read-data outputs, even when all enables are 0.
        for (lane_mask=0; lane_mask<16; lane_mask=lane_mask+1) begin
            clear(); aa=First; ax=1; abe=lane_mask[3:0];
            ad=32'hf0b27315 ^ (32'h11223344 * lane_mask);
            word_zero=masked(word_zero,ad,abe);
            step(0,0,0,0,0,0,0); idle();
            read_a(First,word_zero); read_b(First,word_zero);

            clear(); ba=Last; br=1; bw=1; bbe=lane_mask[3:0];
            bd=32'h19a7e25c ^ (32'h10203041 * lane_mask);
            word_last=masked(word_last,bd,bbe);
            step(0,0,0,0,0,1,0); idle();
            read_a(Last,word_last); read_b(Last,word_last);
        end

        // Both ports can write different words on the same edge.
        clear(); aa=First; ax=1; abe=4'hf; ad=32'h12345678;
        ba=Last; br=1; bw=1; bbe=4'hf; bd=32'h9abcdef0;
        step(0,0,0,0,0,1,0); idle();
        word_zero=ad; word_last=bd;
        read_a(First,word_zero); read_b(Last,word_last);

        // Routed writes preserve the previous read value while producing
        // their ordinary ready response. Consecutive fast reads expose the
        // latest word each edge, without adding a storage pipeline stage.
        clear(); aa=First; aw=1; abe=4'h5; ad=32'hff00ee11;
        step(0,0,0,0,1,0,0); idle(); word_zero=32'h12005611;
        clear(); aa=First; af=1;
        step(1,0,word_zero,0,0,0,0);
        aa=Last; step(1,0,word_last,0,0,0,0);
        aa=First; step(1,0,word_zero,0,0,0,0); idle();

        // CPU read defeats an engine write to the same word; held engine
        // request retries on the next edge, without changing its old data.
        clear(); aa=First; af=1; ba=First; br=1; bw=1; bbe=4'hf; bd=32'h01020304;
        step(1,0,word_zero,0,0,0,0);
        af=0; step(0,0,0,0,0,1,0); idle(); word_zero=bd;
        read_a(First,word_zero); read_b(First,word_zero);

        // CPU write defeats engine read/write at the same word. The retry
        // reads the newly written value, or completes its own later write.
        clear(); aa=First; ax=1; abe=4'hf; ad=32'h1122aabb;
        ba=First; br=1;
        step(0,0,0,0,0,0,0);
        ax=0; step(0,1,0,ad,0,1,0); idle(); word_zero=ad;
        clear(); aa=First; ax=1; abe=4'hf; ad=32'h55aa33cc;
        ba=First; br=1; bw=1; bbe=4'hf; bd=32'h2468ace0;
        step(0,0,0,0,0,0,0);
        ax=0; step(0,0,0,0,0,1,0); idle(); word_zero=bd;
        read_a(First,word_zero);

        // A zero-enable CPU write still blocks a colliding fetch, matching
        // the original conservative whole-word arbitration policy.
        clear(); aa=First; ax=1; abe=0; fa=First; fr=1;
        step(0,0,0,0,0,0,0);
        ax=0; step(0,1,0,word_zero,0,0,1); idle();

        // Engine owns B through its pending response. A simultaneous fetch
        // is accepted only after ownership retires.
        clear(); ba=First; br=1; fa=Last; fr=1;
        step(0,1,0,word_zero,0,1,0);
        br=0; step(0,0,0,0,0,0,0);
        step(0,1,0,word_last,0,0,1); idle();

        // Both read ports may read the same word; routed CPU ready has the
        // same latency as before the storage implementation changed.
        clear(); aa=First; ar=1; fa=First; fr=1;
        step(1,1,word_zero,word_zero,1,0,1);
        idle();

        // Reset immediately after accepted reads must retain both data
        // values, cancel pending responses, and suppress any asserted writes.
        clear(); aa=First; ar=1; ba=Last; br=1;
        step(1,1,word_zero,word_last,1,1,0);
        rst=1; aw=1; ax=1; abe=4'hf; ad=32'hdeadbeef;
        bw=1; bbe=4'hf; bd=32'hbadc0ffe;
        step(0,0,0,0,0,0,0);
        // Change raw read addresses while reset remains active.
        aa=Last; ba=First; fa=First; step(0,0,0,0,0,0,0);
        clear(); rst=0; idle();
        read_a(First,word_zero); read_b(Last,word_last);
        read_a(Last,word_last); read_b(First,word_zero);

        $display("protocol words%0d PASS",Words);
        done=1;
    end
endmodule

module tb_mem_core_protocol;
    wire [3:0] done;
    mem_core_protocol_case #(3) c0(done[0]);
    mem_core_protocol_case #(29) c1(done[1]);
    mem_core_protocol_case #(257) c2(done[2]);
    mem_core_protocol_case #(1024) c3(done[3]);
    initial begin wait(&done); $finish; end
endmodule
