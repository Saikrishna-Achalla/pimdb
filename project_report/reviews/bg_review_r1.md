# Background section review, round 1 (sections/02_background.tex)

VERDICT: FAIL

Score: 3 / 5. The section is clear, short and well organized. A database reader and an architect can both follow it, and the GDDR7 numbers are correct. It fails on a few points an ISCA PIM reviewer would catch right away: three statements about HBM-PIM are wrong (they hold only for AiM), the Q3 semi-join example contradicts the query, "full join" is the wrong term, and Fig. 2(b) leaves out the activate latency. It also lacks two pieces of background the design sections will need: how addresses map to banks, and how lockstep execution constrains where data must sit. All of these are cheap to fix.

## Numbers checked (all correct)
- Bus: 28 Gb/s/pin x 8 pins = 28 GB/s, which matches nBL = 2 tCK = 1.142 ns per 32 B (28.0 GB/s).
- Per bank: nCCDSB = 4 tCK = 2.284 ns per 32 B, or 14.0 GB/s. Two banks fill the bus.
- 16 x 14 = 224 GB/s = 8x. The figure's tick labels (2.3, 4.6, 6.9, 9.1, 11.4, 13.7, 16.0 ns) match multiples of 2.284 ns.
- RTX 5070: 24 x 28 GB/s = 672 GB/s, matching the product spec.
- Q3 at SF1: lineitem has 6,001,215 rows.
- Bib entries exist and match what is cited for (Crystal for memory-bound scans, Abadi/X100 for column stores, Abadi'06 for compression, HBM-PIM/AiM papers for PIM).

## Issues

1. **Lines 140-141: wrong for HBM-PIM (major).** "The PUs have no instruction stream of their own: they do not fetch instructions" is false for HBM-PIM. Its PCU has a 32-entry command register file (CRF) that the host preloads; each DRAM command makes the PCU run the next CRF instruction [lee2021hbmpim, kwon2021hbmpim]. Only AiM matches the sentence, because in AiM each command is the operation (e.g., MAC_ABK). Fix: "Neither design lets a PU fetch from memory, branch on its own, choose its own row address, or talk to other PUs. In AiM each command names one operation; in HBM-PIM each command steps the PU through a short instruction list the host loads in advance."

2. **Line 132 and Fig. 2(a): "a PU next to each bank" is wrong for HBM-PIM (major).** HBM-PIM puts one PU between two banks, 8 PUs per 16-bank pseudo-channel, and its all-bank mode reaches about 4x the external bandwidth, not 8x. Line 134 says both parts "use the same execution model, shown in Figure 2(a)", which overstates the match. Fix: state the HBM-PIM ratio (1 PU per 2 banks) and say that Fig. 2(a) follows AiM's one-PU-per-bank arrangement, which is the one the paper adopts.

3. **Lines 143-145: the global buffer is an AiM feature, presented as if both parts had it (major).** HBM-PIM has no shared per-channel global buffer. Its shared operands go into per-PU register files (GRF/SRF), written by all-bank writes. Fix: write "In AiM, each channel also has a 2 KB global buffer ..." [lee2022gddr6aim, kwon2022aimsystem] and add one clause on how HBM-PIM handles the same need. Also give the buffer size, since later sections will size the PU's operands against it.

4. **Line 25: "full join" is the wrong term (major, terminology).** In SQL, FULL JOIN means FULL OUTER JOIN. DB reviewers will read it that way. Fix: "An (inner) join outputs the matching pairs ...", and use the same term in later sections.

5. **Lines 26-27: the Q3 semi-join example contradicts the query (major).** Q3 outputs `o_orderdate` and `o_shippriority`, which come from orders. So the plan does need columns from the other table, not "only ... whether a lineitem record belongs to a qualifying order". Fix: "The lineitem-orders join needs only two orders columns, and only for the few lineitem records that survive. The plan can therefore first run a semi-join that filters lineitem against the qualifying orders keys, then gather those two columns for the survivors." Fig. 1 draws both joins as plain joins (the join symbol), so the text and figure don't line up either. Either draw the lineitem-orders join as a semi-join followed by a gather, or add a sentence that ties the two together.

6. **Line 32 and line 111: "a filter or a semi-join performs one or two comparisons on each value" (major, precision).** On a GPU, a semi-join is a hash probe. It hashes each key and makes a random access into the hash table, which can involve more than one comparison along a collision chain. That is neither one or two comparisons nor a sequential read. This matters because the paper's argument rests on probes being cheap streaming work. Fix: "A filter does one or two comparisons per value. A hash semi-join does one hash and one table lookup per value. Both do little work per byte read." Then separate the two claims at line 111: filters are bandwidth-bound; probes are bound by bandwidth plus random-access latency when the hash table does not fit in L2. Crystal [shanbhag2020crystal] supports the first claim, and also the second, but only for the case where the hash table fits in cache.

7. **Missing background: how addresses map to channels and banks (major, needed later).** The intro promises "a bank-aligned data layout", and lockstep means every bank works on the same row and column. A reader needs to know that GPUs normally interleave consecutive addresses across channels and banks at fine granularity (a few hundred bytes). In that default layout, a column's values are spread so that "row r, column c in every bank" holds unrelated pieces of data. Fix: add 2-3 sentences after line 123 on GPU address interleaving and say that PIM data must be placed differently. Without this, the later layout section has nothing to build on.

8. **Missing background: what lockstep means for data placement and outputs (major, needed later).** Line 140 lists what PUs cannot do but not the effects. Add one sentence: because all PUs see the same row/column address and get the same operation, (i) each bank must hold its own slice of the column at the same address, (ii) one PIM command processes 32 B per bank, which is 4 x 64-bit, 8 x 32-bit, 16 x 16-bit or 32 x 8-bit values, and (iii) each bank produces its own result that the host must collect. Point (ii) sets up the fixed lane widths used later.

9. **Fig. 2(b): the PIM timeline shows ACTab-to-first-PIM-command as 2.3 ns (major, figure accuracy).** In the modeled part, tRCD = 30 tCK, about 17 ns (bound.py, nRCDRD = 30). The figure therefore implies that opening a row is almost free, which is wrong in a figure "drawn with GDDR7 timing" (caption). Fix: add an axis break labeled "tRCD ~ 17 ns" between ACTab and the first PIM command, or say "activate latency not to scale" in the caption. Normal mode likewise shows no ACT. Say the banks' rows are already open.

10. **Lines 149-153: the switch cost is vague (minor).** "Each switch costs a fixed amount of time" is hand-waving. The paper's model charges 150 ns per switch, twice per offload. Fix: give the number and its source, and say that one offload pays two switches (into PIM mode and back out). Also check the citation. HBM-PIM changes mode through ACT/PRE sequences to reserved row addresses plus a mode-register bit [lee2021hbmpim], not purely by "writing the DRAM's mode registers" [kwon2021hbmpim]. Cite the paper that describes the mechanism you model.

11. **Lines 127-128: the per-bank rate comes from a simulator parameter, without saying so (minor).** nCCDSB is Ramulator 2.1's same-bank column-to-column delay, not a figure readers will find in JESD239 as written. Fix: "In our model (Ramulator 2.1 GDDR7 preset), a bank can issue a column access every 4 clock cycles (2.3 ns) ...", and note that the 8x ratio follows from this parameter. Also say the 224 GB/s assumes the row is already open (rows that are already open, with no activates in between).

12. **Line 128: power limits on activating all banks at once are not mentioned (minor).** Normal DRAM limits how many banks can be activated within a time window (tRRD/tFAW) to cap current draw. ACTab relies on the PIM part being designed for an all-bank activate. Fix: one clause, e.g. "PIM parts relax the normal limits on activates per time window to allow this."

13. **Line 136: "sends each command to all banks" is too broad (minor).** AiM also supports single-bank and 4-bank PIM commands. Fix: "In all-bank PIM mode, ..." or "In the all-bank PIM mode we use, ...".

14. **Line 31: "the final result has ten rows" is a weak example of shrinkage (minor).** The 10 comes from LIMIT 10, not from filtering. Fix: give the record counts after the filters and the semi-join, which you can measure. Lineitem's shipdate filter keeps about half the rows; the join with qualifying orders leaves a few percent. Those numbers support the "leaves move the most data" argument better.

15. **Line 105: "selection mask" should connect to the bitmap Sieve returns (minor).** The abstract and intro rely on a "survivor bitmap". Fix: "A filter writes either a bitmap with one bit per record or a list of qualifying record indices". This defines the bitmap here once.

16. **Line 119: "each with its own command bus" holds for GDDR7, not for HBM pseudo-channels (minor).** Two HBM pseudo-channels share one command bus. Either restrict the sentence to GDDR7, which is the only memory the rest of the section models, or drop HBM from line 118.

17. **Fig. 2(b), normal mode: the bank order on the data bus looks wrong next to the text (minor).** The bus shows B0, B1, ..., B12 in turn, which suggests many banks are needed to fill the bus. The text says two banks are enough. Fix: draw B0, B1, B0, B1, ... (or alternate bank groups), so the figure shows the "two banks fill the bus" point.

18. **Fig. 2 legibility (minor).** Labels such as "RD", "col k", "open row" and "PIM" are about 4 pt in print, and the row-buffer strip in (a) is barely visible. ISCA figures should stay at 6-7 pt or more. Fix: make the timing panel taller, raise the label font to \scriptsize, darken the row-buffer strip, and label it "row buffer". Panel (a) also shows no path for results going from the PUs back to the data bus. Add one, since line 147 relies on it.

19. **Fig. 1 (minor).** The SQL uses abbreviated names (`l_extprice`, `l_disc`). Use the real TPC-H names (`l_extendedprice`, `l_discount`) or say they are shortened in the caption. In the plan, the arrow from the l_shipdate filter crosses into the first join's box. For a simple example, Fig. 1 takes a lot of space as a two-column figure. Consider shrinking it into a single column (stack the SQL above the plan) to save space for issues 7-8.

20. **Overlap with the intro (minor).** Intro paragraph 2 already explains why internal bank bandwidth exceeds the bus bandwidth, and paragraph 5 already says banks cannot communicate. The background repeats both with numbers, which is fine. Shorten the intro to the claim and point to Section II-B for the numbers, so the reader does not get the same explanation twice.

21. **Line 133: "commercial prototypes" (minor wording).** AiM shipped as AiMX sample cards and HBM-PIM was evaluated in a real system (Xilinx Alveo); "commercial prototypes" is acceptable but "industrial prototypes" or "silicon prototypes from Samsung and SK hynix" is more precise. Also the Newton citation [he2020newton] in line 132 is an SK hynix HBM-like design paper, not a GDDR6 product; fine to keep in the general list but not as evidence for "GPU-class commercial" parts.
