# Background section review, round 2 (sections/02_background.tex)

VERDICT: PASS

Score: 4 / 5. The revision fixes every major issue from round 1. The HBM-PIM and AiM statements are now correct and kept apart. The join and semi-join terms are right, and the Q3 example now matches the query. The probe is described correctly as a stream plus random lookups. Fig. 2(b) shows tRCD. The two missing pieces of background (address interleaving, and what lockstep means for layout) are now there. What is left is minor: one small overstatement about HBM-PIM, a figure that shows bank groups the text and model never mention, Fig. 2 floating past the references, small fonts in Fig. 2(b), and a few precision and citation details. None of these would sink the section at ISCA. All are cheap to fix.

## Numbers re-checked
- Ramulator 2.1 `GDDR7_28000_PAM3` (python/ramulator/dram/gddr7.py): tCK = 571 ps, nBL = 2, nCCD = nBL = 2 (channel), nCCDSB = 4 (same bank), nRCDRD = 30, nRL = 24, nRRD = 4. The model has a Channel -> Bank hierarchy with no bank-group level, and no nFAW.
- 32 B / (2 x 0.571 ns) = 28.0 GB/s bus. 32 B / (4 x 0.571 ns) = 14.0 GB/s per bank. 16 x 14 = 224 GB/s = 8x. Correct.
- tRCD = 30 x 0.571 = 17.1 ns, which matches "tRCD ~ 17 ns" in Fig. 2(b). The tick labels (2.3 ... 13.7 ns) are multiples of 2.284 ns, so the normal-mode slots are 1.14 ns, which matches the text.
- AiM global buffer = 2 KB per channel; HBM-PIM CRF = 32 entries, 1 PU per 2 banks. Both correct.
- Q3 selectivities: c_mktsegment is 1 of 5 values (20%). o_orderdate < 1995-03-15 keeps about 48% of the 1992-01-01 to 1998-08-02 range. l_shipdate = orderdate + 1..121 days, so about 54% pass. "Roughly half" is correct.

## Round-1 issues

| # | Issue | Status | Note |
|---|---|---|---|
| 1 | HBM-PIM "no instruction stream" | Fixed | AiM and HBM-PIM are now described separately. See new issue 1 on "branch". |
| 2 | PU per bank wrong for HBM-PIM | Fixed | Now says 1 PU per 2 banks; Fig. 2(a) is labelled AiM-style. |
| 3 | Global buffer presented as shared by both | Fixed | "In AiM ... 2 KB"; HBM-PIM uses per-PU register files. |
| 4 | "full join" | Fixed | Now "(inner) join". |
| 5 | Q3 semi-join example contradicts query | Fixed | Now semi-join, then gather o_orderdate and o_shippriority. Fig. 1 still draws plain joins, which is acceptable because the text says "can be split". |
| 6 | Semi-join is not "one or two comparisons" | Fixed | Filter and probe are now separate claims, with the L2 condition. |
| 7 | Address-to-bank mapping missing | Partly | Paragraph added, but it gives no piece size and no citation (new issue 6). |
| 8 | Lockstep consequences missing | Fixed | Three consequences listed, including the 32 B lane widths. |
| 9 | Fig. 2(b) hides tRCD | Fixed | Axis break labelled "tRCD ~ 17 ns"; caption says not to scale. |
| 10 | Switch cost vague | Partly | 150 ns x 2 is now stated, but not where 150 ns comes from (new issue 5). |
| 11 | nCCDSB is a simulator parameter | Fixed | Text attributes it to the Ramulator 2.1 model and says "already-open rows". |
| 12 | Activate power limits not mentioned | Fixed | tFAW sentence added. The wording needs a small check (new issue 4). |
| 13 | "sends each command to all banks" too broad | Fixed | Now "In all-bank PIM mode". |
| 14 | "ten rows" is a weak example | Partly | LIMIT example removed and selectivities added; the final fraction is still only "a small fraction" (new issue 9). |
| 15 | Define the bitmap | Fixed | "a bitmap with one bit per record". |
| 16 | HBM command bus | Fixed | The sentence is now restricted to GDDR7. |
| 17 | Normal-mode bank order | Fixed | B0/B1 alternate. |
| 18 | Fig. 2 legibility, results path | Partly | Row buffer is darker and in the legend, and the results path was added; timing-panel labels are still 4.5 pt (new issue 3). |
| 19 | Fig. 1 names, arrow, size | Fixed | Caption explains the shortened names and the arrow no longer crosses. Still two columns, which is acceptable. |
| 20 | Intro overlap | Not reviewed | Deliberately out of scope. |
| 21 | "commercial prototypes" | Partly | Body says "silicon prototypes", but the section opener still says "commercial bank-level PIM" (new issue 7). |

## Remaining and new issues

1. **Line 217, "Neither design lets a PU ... branch" (minor, correctness).** HBM-PIM's 32-entry CRF includes a JUMP instruction with a fixed repeat count [lee2021hbmpim], so its PUs do loop. What neither PU can do is branch on data. Fix: "... branch on the data it reads, ..." or "... make data-dependent decisions, ...".

2. **Fig. 2(a), "Bank group 0-3" labels (minor, text/figure/model consistency).** Neither the text nor the modeled part has bank groups: the Ramulator GDDR7 preset has a Channel -> Bank hierarchy with a single same-bank delay (nCCDSB), and Fig. 2(b) alternates B0 and B1, which in panel (a) sit in the *same* group. A DRAM reviewer who knows GDDR6 bank-group timing (tCCD_L vs tCCD_S) will ask why same-group banks can alternate at full bus rate. Fix: drop the group labels and frames (keep the 4x4 layout for space), or add one sentence saying the modeled GDDR7 part has no bank-group timing penalty.

3. **Fig. 2(b) font size (minor, presentation).** Tick labels and the "RD" glyphs are hard-coded at 4.5 pt, and most other labels are `\tiny` (about 5 pt). In print, both are under the usual 6-7 pt minimum. Fix: use `\scriptsize` for the labels, widen the RD hexes (or show every other RD with a "x13" note), and let the panel take a bit more height.

4. **Line 209, tFAW (minor, precision).** The modeled GDDR7 preset has an activate-to-activate limit (nRRD = 4 tCK) but no four-activate window. Whether JESD239 defines tFAW is worth checking before naming it. Fix, written to hold either way: "Opening 16 rows at once draws more current than ordinary DRAM allows (ordinary parts limit how quickly activates may follow one another, e.g., tRRD and tFAW), so ...".

5. **Line 232, source of 150 ns (minor).** The paper states the number but does not justify it. A reviewer will ask whether 150 ns is optimistic. Fix: add a short clause giving its basis, e.g., what the switch sequence consists of in AiM or HBM-PIM (precharge all, a few mode-register or reserved-row commands) and roughly what it costs at GDDR7 timing. Alternatively, say it is a conservative assumption and point to the sensitivity study if the evaluation will have one.

6. **Lines 194-196, "Where data lives" (minor).** "Small pieces" is vague, and the claim has no citation. Fix: give the order of magnitude ("a few hundred bytes to a few KB per channel, then the next channel") and cite a GPU address-mapping source, or say "in our model, X B". The later layout section will refer back to this size.

7. **Line 63 vs line 200, "commercial" (minor, consistency).** The opener says "how commercial bank-level PIM computes", but the body correctly says "silicon prototypes". Fix: "how industrial bank-level PIM prototypes compute inside it".

8. **No sentence saying GDDR7-PIM does not exist (minor, clarity).** The section models GDDR7, but the PIM parts it describes are HBM2 and GDDR6. Fig. 2's caption ("drawn with GDDR7 timing", "AiM-style") implies a modeling choice the text never states. Fix: one sentence at the end of the "Lockstep bank-level PIM" paragraph: "No GDDR7 PIM part exists yet; throughout the paper we assume AiM's organization on the GDDR7 timing above."

9. **Line 91, "only a small fraction" (minor).** This is the one place where a number would make the "leaves move the most data" point concrete. Fix: give the measured count of lineitem records that pass both the shipdate filter and the semi-join at SF1. My estimate is about 30 K records (about 0.5%), since Q3 at SF1 has about 11.6 K groups before LIMIT. Please measure it rather than use my estimate.

10. **Line 165 vs Q3 (minor, precision).** "Builds a hash table on the smaller side, usually the dimension table": in Q3 the build side of the lineitem join is `orders`, which the schema paragraph classified as neither fact nor dimension (it calls line items "line items of customer orders"). Fix: "on the primary-key side (usually a dimension table)". This also matches the FK-PK wording used everywhere else.

11. **Line 171, "A probe also streams the full foreign-key column" (minor).** In an engine like Sirius, the probe often runs after the filter and reads only the surviving keys (in Q3, about half of l_orderkey). Fix: "A probe streams the foreign-key column (all of it, or the records that survived the filters below it), and in addition ...".

12. **Fig. 2(b), normal mode omits read latency (minor).** Data appears one 1.14 ns slot after each RD, but the read latency in the model is nRL = 24 tCK (about 14 ns). The PIM half now marks its delay; the normal half should too. Fix: shift the data row with a break labelled "read latency ~14 ns", or add "(read latency not drawn)" to the panel title.

13. **Fig. 2 placement (minor, layout).** In the compiled PDF, Fig. 2 lands on page 5, after the references. This will fix itself once later sections exist. If not, move the `figure*` source to just before `\subsection{GPU DRAM ...}` so it floats to the top of the next page.

14. **Citations (minor).**
    - Line 75: DuckDB [raasveldt2019duckdb] is a weak source for dictionary encoding. Abadi'06 alone is enough, or add a column-store survey.
    - Line 188: the text says "Ramulator 2.1" but cites the Ramulator 2.0 CAL paper. Write "Ramulator 2.1 [luo2024ramulator2]" with a footnote naming the release, or "Ramulator 2".
