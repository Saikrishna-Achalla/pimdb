// Early row switch at circuit level (tpch/levels/NOTES.md): pu_decoder + 16 PUs (rtl/src, unchanged), each bank with
// its own row words, real SF10 data (gen_early.py). Every step ends: PREA, PRD to banks 0..k-1, ACTAB, PRD k..15.
// From the PREA slot to the next step's first PCMP the row is closed or opening: the testbench then drives the
// sense-amp word x, the normal array read data arr_data and the Global Buffer bus to X (Icarus, 4-state) or to fresh
// random values every slot (Verilator, or +RANDX). A PRD word that depended on any of them would show X / a mismatch.
// The PRD word of the addressed bank must equal the bare.py bitmap of that bank and step (!==, so X fails).
// Slot timing as rtl/tb/tb_chan.sv: one clock = one column-command slot; op one slot after issue (stage 2).
`timescale 1ns/1ps
module tb_early;
  import pu_pkg::*;
  parameter bit HAS_JOIN = 0, HAS_SETSEL = 0, HAS_XREG = 1;
  parameter int MAXN = 4000;
  logic clk = 0, rst_n = 0;
  logic [31:0]  C [MAXN];
  logic [255:0] X [16*MAXN], G [MAXN], ERD [MAXN];
  int n, errs = 0, prds = 0, closed_prds = 0, randx = 0;
  string dir;
  logic cmd_valid; op_t cmd_op; logic [3:0] cmd_bank; logic [5:0] cmd_addr, cmd_gbidx; logic [2:0] cmd_cc;
  logic cmd_pmc_dst, cmd_pmc_inv; logic [1:0] cmd_pmc_src, cmd_pmc_op;
  logic x_en; op_t op; logic [5:0] addr; logic [2:0] cc; logic pmc_dst, pmc_inv, gb_w0; logic [1:0] pmc_src, pmc_op;
  logic [15:0] prd_sel;
  logic [255:0] xb [16];
  logic [255:0] gb, arr;
  logic [255:0] rd [16];
  pu_decoder dec (.*);
  for (genvar b = 0; b < 16; b++) begin : g_b
    pu #(.HAS_JOIN(HAS_JOIN), .HAS_SETSEL(HAS_SETSEL), .HAS_XREG(HAS_XREG)) u (
      .clk(clk), .x_en(x_en), .x(xb[b]), .op(op), .addr(addr), .cc(cc), .pmc_dst(pmc_dst), .pmc_src(pmc_src),
      .pmc_inv(pmc_inv), .pmc_op(pmc_op), .prd_sel(prd_sel[b]), .gb_w0(gb_w0), .gb(gb), .arr_data(arr),
      .rd_data(rd[b]));
  end
  function automatic logic [255:0] junk();
    logic [255:0] v;
    if (randx) begin
      for (int i = 0; i < 8; i++) v[32*i +: 32] = $urandom;
    end else v = 'x;
    return v;
  endfunction
  initial begin
    int fd, k;
    logic [31:0] c, cp;
    logic closed_now, closed_prev;
`ifdef VERILATOR
    randx = 1;
`endif
    if ($test$plusargs("RANDX")) randx = 1;
    if (!$value$plusargs("VEC=%s", dir)) dir = "vec/q6_ok";
    fd = $fopen({dir, "/n.txt"}, "r");
    k = $fscanf(fd, "%d", n);
    $fclose(fd);
    $readmemh({dir, "/ctrl.hex"}, C);
    $readmemh({dir, "/x.hex"}, X);
    $readmemh({dir, "/gb.hex"}, G);
    $readmemh({dir, "/rd.hex"}, ERD);
    cmd_valid = 0;
    cmd_op = OP_NOP;
    #3 rst_n = 1;
    #2;
    for (int t = 0; t <= n; t++) begin
      c  = (t < n) ? C[t] : 32'd0;
      cp = (t >= 1) ? C[t-1] : 32'd0;
      closed_now  = c[16];
      closed_prev = cp[16];
      cmd_valid = (t < n) && c[15];
      cmd_op = op_t'(c[3:0]);
      cmd_addr = c[9:4];
      cmd_cc = '0; cmd_pmc_dst = 0; cmd_pmc_src = '0; cmd_pmc_inv = 0; cmd_pmc_op = '0;
      cmd_bank = c[13:10];
      cmd_gbidx = c[14] ? 6'd0 : 6'd1;
      for (int b = 0; b < 16; b++) begin
        if (HAS_XREG) xb[b] = (t < n && !closed_now) ? X[16*t + b] : junk();          // stage 1 word
        else          xb[b] = (t >= 1 && !closed_prev) ? X[16*(t-1) + b] : junk();    // stage 2 word
      end
      gb  = (t >= 1 && cp[3:0] == 4'd1) ? G[t-1] : junk();       // the bus carries data only for a PWGB
      arr = (closed_prev || closed_now) ? junk() : {8{32'hA5C3_0F01 ^ t}};
      #1;
      if (t >= 1 && cp[17]) begin
        prds++;
        if (cp[16]) closed_prds++;
        if (rd[cp[13:10]] !== ERD[t-1]) begin
          errs++;
          if (errs < 6) $display("PRD mismatch slot %0d bank %0d row_closed %0d: got %h want %h", t - 1, cp[13:10],
                                 cp[16], rd[cp[13:10]], ERD[t-1]);
        end
        for (int b = 0; b < 16; b++)
          if (b != cp[13:10] && rd[b] !== arr) begin
            errs++;
            if (errs < 6) $display("read path not transparent slot %0d bank %0d", t - 1, b);
          end
      end
      #4 clk = 1;
      #5 clk = 0;
    end
    $display("RESULT early %s randx=%0d: %0d slots, %0d PRDs (%0d with the row closed / opening), %0d errors", dir,
             randx, n, prds, closed_prds, errs);
    $finish;
  end
endmodule
