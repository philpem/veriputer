// Source: IMS T425 datasheet table5.9 p32; zero table5.3 note7 / figure5.19.
// Independent factual expectations; no external reference files imported.
module tb_mem_t425_presets;
wire [16:0] done;
mem_t425_preset_case #(.T1(1),.T2(1),.T3(1),.T4(1),.T5(1),.T6(1),.S1(30),.S2(1),.S3(3),.S4(5),.PIN(0),.EARLY(0),.REFRESH(1),.INTERVAL(72)) p0(done[0]);
mem_t425_preset_case #(.T1(1),.T2(2),.T3(1),.T4(1),.T5(1),.T6(2),.S1(30),.S2(1),.S3(2),.S4(7),.PIN(1),.EARLY(0),.REFRESH(1),.INTERVAL(72)) p1(done[1]);
mem_t425_preset_case #(.T1(1),.T2(2),.T3(1),.T4(1),.T5(2),.T6(3),.S1(30),.S2(1),.S3(2),.S4(7),.PIN(2),.EARLY(0),.REFRESH(1),.INTERVAL(72)) p2(done[2]);
mem_t425_preset_case #(.T1(2),.T2(3),.T3(1),.T4(1),.T5(2),.T6(3),.S1(30),.S2(1),.S3(3),.S4(8),.PIN(3),.EARLY(0),.REFRESH(1),.INTERVAL(72)) p3(done[3]);
mem_t425_preset_case #(.T1(1),.T2(1),.T3(1),.T4(1),.T5(1),.T6(1),.S1(3),.S2(1),.S3(2),.S4(3),.PIN(4),.EARLY(1),.REFRESH(1),.INTERVAL(72)) p4(done[4]);
mem_t425_preset_case #(.T1(1),.T2(1),.T3(2),.T4(1),.T5(2),.T6(1),.S1(5),.S2(1),.S3(2),.S4(3),.PIN(5),.EARLY(1),.REFRESH(1),.INTERVAL(72)) p5(done[5]);
mem_t425_preset_case #(.T1(2),.T2(1),.T3(2),.T4(1),.T5(3),.T6(1),.S1(6),.S2(1),.S3(2),.S4(3),.PIN(6),.EARLY(1),.REFRESH(1),.INTERVAL(72)) p6(done[6]);
mem_t425_preset_case #(.T1(2),.T2(2),.T3(2),.T4(1),.T5(3),.T6(2),.S1(7),.S2(1),.S3(3),.S4(4),.PIN(7),.EARLY(1),.REFRESH(1),.INTERVAL(72)) p7(done[7]);
mem_t425_preset_case #(.T1(1),.T2(1),.T3(1),.T4(1),.T5(1),.T6(1),.S1(30),.S2(1),.S3(2),.S4(3),.PIN(8),.EARLY(1),.REFRESH(0),.INTERVAL(0)) p8(done[8]);
mem_t425_preset_case #(.T1(1),.T2(1),.T3(2),.T4(1),.T5(2),.T6(1),.S1(30),.S2(2),.S3(5),.S4(9),.PIN(9),.EARLY(1),.REFRESH(0),.INTERVAL(0)) p9(done[9]);
mem_t425_preset_case #(.T1(2),.T2(2),.T3(2),.T4(2),.T5(4),.T6(2),.S1(30),.S2(2),.S3(3),.S4(8),.PIN(10),.EARLY(0),.REFRESH(1),.INTERVAL(72)) p10(done[10]);
mem_t425_preset_case #(.T1(3),.T2(3),.T3(3),.T4(3),.T5(3),.T6(3),.S1(30),.S2(2),.S3(4),.S4(13),.PIN(11),.EARLY(0),.REFRESH(1),.INTERVAL(72)) p11(done[11]);
mem_t425_preset_case #(.T1(1),.T2(1),.T3(2),.T4(1),.T5(2),.T6(1),.S1(4),.S2(1),.S3(2),.S4(3),.PIN(12),.EARLY(1),.REFRESH(1),.INTERVAL(72)) p12(done[12]);
mem_t425_preset_case #(.T1(2),.T2(1),.T3(2),.T4(1),.T5(2),.T6(2),.S1(5),.S2(1),.S3(2),.S4(3),.PIN(13),.EARLY(1),.REFRESH(1),.INTERVAL(72)) p13(done[13]);
mem_t425_preset_case #(.T1(2),.T2(2),.T3(2),.T4(1),.T5(3),.T6(2),.S1(6),.S2(1),.S3(3),.S4(4),.PIN(14),.EARLY(1),.REFRESH(1),.INTERVAL(72)) p14(done[14]);
mem_t425_preset_case #(.T1(2),.T2(1),.T3(2),.T4(3),.T5(3),.T6(3),.S1(8),.S2(1),.S3(2),.S4(3),.PIN(15),.EARLY(1),.REFRESH(1),.INTERVAL(72)) p15(done[15]);
mem_t425_preset_case #(.T1(4),.T2(4),.T3(4),.T4(4),.T5(4),.T6(4),.S1(31),.S2(30),.S3(30),.S4(18),.PIN(31),.EARLY(0),.REFRESH(1),.INTERVAL(72)) p16(done[16]);
initial begin wait(&done);$display("all17presets read/write masks PASS");$finish;end
initial begin #10000;$fatal(1,"timeout");end
endmodule
