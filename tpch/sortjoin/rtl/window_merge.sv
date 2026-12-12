// Window merge in the memory controller (tpch/sortjoin, synthesis estimate only): the window for ranks
// base .. base+255 with the bit of rank k at position k mod 256 is, bit by bit, word A = S[256a .. 256a+255]
// (a = base / 256) where the position p >= base mod 256, else word B = the next aligned word.
module window_merge (
  input  logic [255:0] a,
  input  logic [255:0] b,
  input  logic [7:0]   off,     // base mod 256
  output logic [255:0] w
);
  for (genvar p = 0; p < 256; p++) begin : g
    assign w[p] = (p >= off) ? a[p] : b[p];
  end
endmodule
