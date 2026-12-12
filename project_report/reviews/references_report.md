# References report (pass of 2026-12-11)

Scope: `refs.bib`, and the `\cite` markers in `sections/00_abstract.tex`, `01_introduction.tex`, `02_background.tex`.
Sections 03-09 are empty, so the ranked list in section 5 is what they should draw on.

How entries were checked:
- DOI entries: the Crossref record for the DOI (title, authors, venue, year, pages). All 145 DOI entries that were in `refs.bib` before this pass were re-checked this way; 143 match exactly and the other 2 are harmless (see 1.3).
- arXiv entries: the arXiv API record.
- CIDR papers: the CIDR program page plus the PDF.
- BLIMP (Devic et al.): the full PDF at `/home/sai/cs254_project/Taking_Analytic_Databases_to_the_Bank.pdf`.
- Membrane: the Crossref record for the TACO DOI, plus the full text of arXiv v1 (2504.06473). The TACO text itself was not opened.
- DBLP could not be used (it blocks automated access). JEDEC's site also blocks automated access, so the two JEDEC standards were confirmed through the JEDEC press releases as reproduced by trade press.

Counts: 26 cited entries (20 before this pass + 6 existing keys newly cited). 26 verified, 0 fixed, 0 unconfirmed. 58 new entries added to `refs.bib` (243 total). The paper builds with no undefined citations and no BibTeX warnings; a test document with `\nocite{*}` also compiles all 243 entries cleanly.

---

## 1. Verification of every cited entry

### 1.1 Entries cited before this pass

| Key | Status | What changed | Source | Supports the sentence it is cited for? |
|---|---|---|---|---|
| raasveldt2019duckdb | verified | none | https://doi.org/10.1145/3299869.3320212 | Yes (CPU in-memory analytical DBMS). |
| bress2014gpudb | verified | none | https://doi.org/10.1007/978-3-662-45761-0_1 | Yes (survey of GPU database systems). |
| shanbhag2020crystal | verified | none | https://doi.org/10.1145/3318464.3380595 | Yes for "shift to GPUs" and for "bounded by memory bandwidth". See 4.1 for the limit of the second use. |
| cao2023gpudb | verified | none | https://doi.org/10.14778/3632093.3632107 | Yes (GPU DBMS characterization). |
| heavyai2026heavydb | verified (web resource) | none | https://github.com/heavyai/heavydb (HTTP 200) | Yes (a GPU engine). |
| nvidia2026cudf | verified (web resource) | none. Note: the docs URL in the entry now redirects to `https://docs.nvidia.com/cudf/...`; it still resolves. | https://github.com/NVIDIA/cudf (HTTP 200) | Yes (operators as kernels over columns). |
| aramburu2025theseus | verified (arXiv only) | none; no published venue found | https://arxiv.org/abs/2508.05029 | Yes. |
| yogatama2026sirius | verified | none | https://www.cidrdb.org/cidr2026/program.html ; https://www.cidrdb.org/cidr2026/papers/p12-yogatama.pdf ; arXiv 2508.04701 | Yes (GPU-native engine built on cuDF kernels). |
| lutz2020pump | verified | none | https://doi.org/10.1145/3318464.3389705 | Only partly. See 4.1. |
| he2020newton | verified | none | https://doi.org/10.1109/micro50266.2020.00040 | Yes for bank-level PIM. Not for the DDR comparison in intro line 16 (see 4.3). |
| lee2021hbmpim | verified | none | https://doi.org/10.1109/isca52012.2021.00013 | Yes for bank-level PIM in HBM. See 4.8 for "beside each bank". |
| kwon2021hbmpim | verified | none | https://doi.org/10.1109/isscc42613.2021.9365862 | Yes. |
| lee2022gddr6aim | verified | none | https://doi.org/10.1109/isscc42614.2022.9731711 | Yes. |
| kwon2022aimsystem | verified | none. Crossref lists 42 authors, but the 42nd is the affiliation "SK hynix" entered as a person; the 41 names in the entry are right. | https://doi.org/10.1109/hcs55958.2022.9895629 | Yes. |
| devaux2019upmem | verified | none | https://doi.org/10.1109/hotchips.2019.8875680 | Yes (CPU host, DDR4 DIMMs). |
| baumstark2023pim | verified | none | https://doi.org/10.1145/3592980.3595323 | Yes (UPMEM). |
| frouzakis2025pimdal | verified (arXiv only) | none; no published venue found | https://arxiv.org/abs/2504.01948 | Yes (UPMEM). |
| shekar2026membrane | verified | none. Crossref gives "Martinez, Jose"; arXiv gives "Martínez, José F." The entry follows the publisher record. | https://doi.org/10.1145/3786775 ; text read at https://arxiv.org/abs/2504.06473 | Yes. The numbers in intro line 24 match arXiv v1 (see 4.5). |
| devic2026bank | verified | none | https://doi.org/10.1109/ISCA66397.2026.00039 ; local PDF read in full | Yes. The description in intro line 25 matches the paper (RISC-V core per DDR4 bank; host-built, row-buffer-aligned hash table replicated to every bank; serial probes with chain traversal). See 4.4. |
| jedec2022hbm3 | verified (secondary) | none | JEDEC press release of 27 Jan 2022, e.g. https://www.businesswire.com/news/home/20220127005320/en/JEDEC-Publishes-HBM3-Update-to-High-Bandwidth-Memory-HBM-Standard | Yes as the HBM standard. Not for the DDR comparison (see 4.3). |

### 1.2 Existing entries newly cited in this pass

| Key | Status | Source |
|---|---|---|
| boncz2005x100 | verified | https://www.cidrdb.org/cidr2005/program.html (title, authors, P19.pdf) |
| leis2014morsel | verified | https://doi.org/10.1145/2588555.2610507 |
| lim2023pidjoin | verified | https://doi.org/10.1145/3589258 |
| lee2024spidjoin | verified | https://doi.org/10.1145/3698827 |
| jedec2024gddr7 | verified (secondary) | JEDEC press release of 5 Mar 2024 (JESD239), e.g. https://www.businesswire.com/news/home/20240305637931/en/JEDEC-Publishes-GDDR7-Graphics-Memory-Standard |
| bernstein1981semijoins (new entry) | verified | https://doi.org/10.1145/322234.322238 |

### 1.3 The rest of refs.bib (uncited)

All 145 pre-existing DOI entries were compared with Crossref on title, year, pages and author count. Two differences, both harmless: `kwon2022aimsystem` (above) and `zukowski2006superscalar` (the entry has page "59", Crossref has "59-59"). The 40 entries without a DOI (arXiv, CIDR, web pages, standards, data sheets) were not all re-opened in this pass; the ones named in section 5 were (hepkema2026instruction, tajdari2025jspim, boncz2005x100, yogatama2026sirius, aramburu2025theseus, frouzakis2025pimdal).

---

## 2. New entries added to refs.bib

All are in the block headed `% ===== (4) added in the references pass of 2026-12-11`, each with a `% verified:` line. Source is `https://doi.org/<doi>` unless stated.

### Semi-joins, FK-PK joins, bitmap/Bloom filters, sideways information passing

| Key | Why it matters to Sieve | DOI / URL |
|---|---|---|
| bernstein1981semijoins | Origin of the semi-join as a way to reduce relations before joining. | 10.1145/322234.322238 |
| yang2024predicate | Predicate Transfer: pre-filter every table with Bloom filters passed along the join graph. The software form of what Sieve does in the bank. | https://www.cidrdb.org/cidr2024/papers/p22-yang.pdf |
| zhao2025rpt | Robust Predicate Transfer (SIGMOD 2025): semi-join pre-filtering makes join order nearly irrelevant. | 10.1145/3725283 |
| zhao2026bitmapfilters | Bitmap filters for semi-join reduction in Microsoft SQL Server (CIDR 2026). Shows the technique is in production engines. | https://www.cidrdb.org/cidr2026/papers/p29-zhao.pdf |
| zhu2017lip | Lookahead Information Passing: Bloom filters from all dimension tables applied to the fact scan on star schemas (SSB). | 10.14778/3090163.3090167 |
| ding2020bitvector | Bitvector filters in the query optimizer for decision-support queries. Relevant to the cost-based offload decision. | 10.1145/3318464.3389769 |
| kandula2019dip | Data-induced predicates pushed across joins using per-partition statistics. | 10.14778/3368289.3368292 |
| ives2008sip | Sideways information passing. | 10.1109/icde.2008.4497486 |
| neumann2009rdfjoin | Sideways information passing in sort-ordered scans (RDF-3X). Close to "key-ordered layout plus semi-join". | 10.1145/1559845.1559911 |
| shrinivas2013vertica | Sideways information passing and late materialization in a commercial column store. | 10.1109/icde.2013.6544909 |
| abadi2008columnrow | The invisible join: star joins rewritten as predicates on fact-table foreign keys that produce bitmaps. The closest software ancestor of "semi-join, then bitmap, then gather". | 10.1145/1376616.1376712 |
| oneil1995bitmapjoin | Bitmapped join indices for star joins. | 10.1145/211990.212001 |
| valduriez1987joinindices | Join indices: precomputed join structure, an alternative to denormalization. | 10.1145/22952.22955 |
| li2014widetable | WideTable denormalization, the technique Membrane builds on. | 10.14778/2732951.2732965 |
| wang2025yannakakisplus | Practical Yannakakis-style semi-join evaluation (SIGMOD 2025). | 10.1145/3725423 |
| bekkers2025yannakakis | Yannakakis semi-join passes engineered for column stores. | 10.14778/3742728.3742737 |
| birler2024diamond | Diamond-hardened joins: splitting a join into a semi-join-like lookup and a later expand. | 10.14778/3681954.3681995 |
| bloom1970spacetime | Bloom filters. | 10.1145/362686.362692 |
| lang2019filters | Bloom vs. cuckoo filters as join pre-filters; when a pre-filter pays off. | 10.14778/3303753.3303757 |
| leis2015job | Join Order Benchmark; its join graphs are key/foreign-key edges (candidate support for the FK-PK claim, see 4.6). | 10.14778/2850583.2850594 |
| blanas2011hashjoin | Main-memory hash joins; evaluates PK-FK joins with a 1:16 size ratio "to mimic the common decision support settings". | 10.1145/1989323.1989328 |
| balkesen2013hashjoin | Hardware-conscious hash joins. | 10.1109/icde.2013.6544839 |
| schuh2016joins | Comparison of thirteen main-memory equi-joins. | 10.1145/2882903.2882917 |
| albutiu2012sortmerge | Sort-merge joins in main memory. Relevant because Sieve's layout is key-ordered. | 10.14778/2336664.2336678 |

### GPU query processing

| Key | Why it matters | DOI / URL |
|---|---|---|
| he2009gdb | Early relational query co-processing on GPUs (GDB). | 10.1145/1620585.1620588 |
| paul2016gpl | GPU pipelined query engine. | 10.1145/2882903.2915224 |
| rui2017equijoin | GPU hash and sort-merge equi-joins. | 10.1145/3085504.3085521 |
| chrysogelos2019hetexchange | CPU-GPU JIT engine (Proteus). | 10.14778/3303753.3303760 |
| raza2020gpu | How GPU engines age with hardware; interconnect and memory limits. | https://www.cidrdb.org/cidr2020/papers/p18-raza-cidr20.pdf |
| yogatama2022mordred | CPU-GPU data placement; GPU memory capacity as the limit (supports the "denormalization does not suit GPUs" argument). | 10.14778/3551793.3551809 |
| yogatama2024lancelot | Multi-GPU hybrid DBMS, same line as Crystal and Sirius. | 10.14778/3704965.3704977 |
| lutz2022triton | GPU joins whose state exceeds GPU memory. | 10.1145/3514221.3517911 |
| wu2025gpujoins | State-of-the-art GPU joins and group-by (SIGMOD 2025). A baseline the evaluation should name. | 10.1145/3709689 |
| boeschen2024golap | GPU in the data path with pruning before data reaches the GPU. | 10.1145/3698812 |
| junger2025bloomgpu | GPU Bloom filters (in cuCollections). The GPU-side alternative to an in-bank semi-join. | https://arxiv.org/abs/2512.15595 |
| wu2026eiger | Faster cuDF-style operators; says processing inside the GPU, not data movement, is the bottleneck with fast interconnects. | https://arxiv.org/abs/2607.04489 |

### Near-data filtering and scan acceleration

| Key | Why it matters | DOI |
|---|---|---|
| do2013smartssd | Selection and aggregation pushed into SSDs. | 10.1145/2463676.2465295 |
| woods2014ibex | FPGA storage engine with selection and group-by offload. | 10.14778/2732967.2732972 |
| jo2016yoursql | Early filtering in storage. | 10.14778/2994509.2994512 |
| gu2016biscuit | Near-data processing framework in SSDs (ISCA). | 10.1109/isca.2016.23 |
| koo2017summarizer | Near-storage filtering (MICRO). | 10.1145/3123939.3124553 |
| istvan2017caribou | Selection pushed into smart storage nodes. | 10.14778/3137628.3137632 |
| yang2021flexpushdowndb | Filter and bitmap pushdown to storage. | 10.14778/3476249.3476265 |
| willhalm2009simdscan | SIMD scans over bit-packed columns. | 10.14778/1687627.1687671 |
| feng2015byteslice | Byte-aligned scan layout. Relevant to the fixed 8/16/32/64-bit lane choice. | 10.1145/2723372.2747642 |
| hentschel2018columnsketches | Scan accelerator with small fixed-width codes. | 10.1145/3183713.3196911 |
| sidirourgos2013imprints | Column imprints (lightweight secondary index for scans). | 10.1145/2463676.2465306 |
| lang2016datablocks | Data Blocks: per-block min/max skipping on compressed columns. | 10.1145/2882903.2882925 |

### PIM hardware and PIM for databases

| Key | Why it matters | DOI |
|---|---|---|
| mutlu2022primer | General PIM background. | 10.1007/978-981-16-7487-7_7 |
| gao2019computedram | Bulk-bitwise compute in unmodified DRAM. | 10.1145/3352460.3358260 |
| hyun2024pathfinding | Simulator-based study of UPMEM and future PIM designs. | 10.1109/hpca57654.2024.00029 |
| lee2024pimmmu | Cost of host-to-PIM data transfer and relayout. | 10.1109/micro61859.2024.00053 |
| park2024cxlpnm | Samsung LPDDR-based CXL-PNM platform. | 10.1109/hpca57654.2024.00078 |
| lee2022axdimmdb | Samsung and SAP: in-memory database scans on AxDIMM. Industrial precedent for scan offload to memory. | 10.1145/3533737.3535093 |
| baumstark2023scan | Table scans on UPMEM. | 10.1007/s13222-023-00456-z |
| jibril2024aggregation | Aggregation on UPMEM (ICDE 2024). | 10.1109/icde60146.2024.00300 |
| tome2018hipe | Predicated selection scans in HMC logic. | 10.23919/date.2018.8342015 |
| santos2022ndpoperators | Database operators, including a Bloom join, on a near-memory vector unit. | 10.1109/pdp55904.2022.00028 |

---

## 3. \cite changes made in the .tex files

Only `\cite` markers were touched. No words were changed.

| File | Line | Before | After | Reason |
|---|---|---|---|---|
| sections/01_introduction.tex | 5 | `\cite{raasveldt2019duckdb}` | `\cite{boncz2005x100,leis2014morsel,raasveldt2019duckdb}` | "For a long time ... designed around multicore CPUs" rested on one 2019 demo paper. Added MonetDB/X100 and morsel-driven parallelism (HyPer). |
| sections/01_introduction.tex | 15 | `\cite{devaux2019upmem,baumstark2023pim,frouzakis2025pimdal,shekar2026membrane,devic2026bank}` | `\cite{devaux2019upmem,baumstark2023pim,lim2023pidjoin,lee2024spidjoin,frouzakis2025pimdal,shekar2026membrane,devic2026bank}` | PID-Join and SPID-Join (SIGMOD) are the main join-on-PIM papers for CPU + DDR4 (UPMEM), and the next paragraph is about joins. |
| sections/01_introduction.tex | 16 | `\cite{he2020newton,lee2021hbmpim,lee2022gddr6aim,jedec2022hbm3}` | `\cite{he2020newton,lee2021hbmpim,lee2022gddr6aim,jedec2024gddr7,jedec2022hbm3}` | The sentence names GDDR7 and HBM but cited only the HBM standard. |
| sections/02_background.tex | 13 | `is a \emph{semi-join}: it acts` | `is a \emph{semi-join}~\cite{bernstein1981semijoins}: it acts` | Source for the term where it is defined. |

---

## 4. Claims that sources contradict, or that still lack support

Nothing below was edited in the text.

### 4.1 Intro line 8 (and abstract line 3): "even on GPUs, analytical queries remain fundamentally bottlenecked by data movement ... leaving much of the processor's compute capacity underutilized" — partly contradicted

- Hepkema et al., "Over the Memory Wall, Into the Instruction Wall" (arXiv 2608.13696, Aug 2026; key `hepkema2026instruction`) profiles cuDF on TPC-H on an L4 (GDDR6) and a GH200 (HBM). Abstract: "Previously, query performance was bound by memory bandwidth, but the increase in memory bandwidth has not resulted in a proportional speedup of cuDF kernels ... when memory bandwidth is increased, kernels become compute bound." The GH200 has 13.4x the bandwidth but is only 5.2x faster.
- Eiger (arXiv 2607.04489; `wu2026eiger`) says the same from the engine side: "query processing within the GPU, rather than data movement, is the dominant bottleneck".
- `lutz2020pump` is about the CPU-to-GPU interconnect (NVLink), not the bus between GPU DRAM and GPU cores, so it does not support the sentence as written.
- `shanbhag2020crystal` does support "bounded by memory bandwidth" for hand-tuned kernels.
- A reviewer who knows Hepkema et al. will raise this. The claim holds for GDDR-class GPUs and for lean kernels; it does not hold as a general statement for cuDF on HBM GPUs. The paper's own lean-kernel measurements are the natural support.

### 4.2 Intro line 15, intro line 22 and abstract line 5: prior database PIM is "CPU + commodity DDR" and handles joins by "one of two strategies" — contradicted by Darwin and JSPIM

- Darwin (IEEE TETC 13(3), 2025; `kim2025darwin`; KAIST + SK hynix). Its host is a CPU, but the design is "based on the latest GDDR6" timing and reports 5.6% area overhead. It puts a SIMD unit in every bank for regular operators and a second unit per bank group for join and project. It uses neither denormalization nor a general-purpose core per bank. It is evaluated on TPC-H. Sources: https://doi.org/10.1109/TETC.2024.3493132 and https://arxiv.org/abs/2305.13970.
- JSPIM (arXiv 2508.08503; `tajdari2025jspim`). Search engines in each subarray plus rank-level logic do hash joins and selects; it reports 7% data overhead and 2.1% chip area, on SSB.
- PID-Join, SPID-Join and PIMDAL run partitioned hash or sort-merge joins on UPMEM's per-bank DPUs. They fit the "general-purpose core per bank" group only loosely (they repartition data through the host rather than replicate a hash table).
- So "one of two strategies" is not complete, and "commodity DDR" does not describe Darwin's GDDR6 configuration.

### 4.3 Intro line 16: GPU memories "pack smaller banks into much tighter die area and operate under far stricter thermal budgets" than DDR — not supported by the cited sources

None of the five cited sources (Newton, HBM-PIM, GDDR6-AiM, JESD239, JESD238) compares bank size, die area or thermal limits against DDR. Each part of the sentence needs its own source or a number: bank capacity per channel for GDDR7 and HBM3 against a DDR4/DDR5 part of equal density; logic area available per bank; power or temperature limits of a stacked HBM die. BLIMP assumes 32 MB banks in DDR4, which is not obviously larger than a GDDR7 bank, so "smaller banks" in particular needs a number.

### 4.4 Intro line 25: BLIMP's per-bank core "exceeds the tight capacity, area, and thermal budgets of GDDR7 and HBM dies" — unsupported, and BLIMP states a small area number

Devic et al., footnote 1: "Prior works have shown this overhead to be <= 4% of the bank area", citing Devic et al., ISCA 2022 (`devic2022topim`). Sieve's own figure is about 4% of a GDDR7 die. As written, the sentence has no evidence, and a reviewer can quote BLIMP's 4% against it. It needs the paper's own area and power comparison, or an argument about what a core needs that a GDDR7/HBM bank cannot give (independent row activation per bank, 32 MB of hash table copied into every bank).

### 4.5 Intro line 24: Membrane numbers — match arXiv v1, not checked against the TACO text

arXiv v1 says: full denormalization costs "73% for SSB and exceeding available memory for TPC-H"; dictionary encoding limits overhead "to 9-17% in our experiments"; partial denormalization uses "static analysis of the workload". All three statements in the sentence are supported. Two cautions: (a) arXiv v1 is inconsistent with itself ("17% / 13% additional space for SSB / TPC-H" in the contributions, "17% and 9%" in the evaluation); (b) the TACO version (the one cited) was not opened, so the numbers should be checked there once.

### 4.6 Intro line 29 and abstract line 7: "the overwhelming majority of joins are foreign-key–primary-key joins" — no citation

No source read in this pass states this directly. Candidates that come close: `blanas2011hashjoin` (uses PK-FK joins "to mimic the common decision support settings"), `leis2015job` (JOB join graphs are key/foreign-key edges plus transitive FK-FK edges), `oneil2009ssb` and `abadi2008columnrow` (star schemas, where every join is fact-FK to dimension-PK). The strongest support would be the paper's own count over TPC-H, SSB and JOB.

### 4.7 Background line 126: "224 GB/s versus 28 GB/s for one GDDR7 channel" — no citation

These come from the Ramulator GDDR7 timing preset (per `reviews/bg_review_r2.md`). The sentence, or the methodology section, should cite `luo2024ramulator2` and `jedec2024gddr7`.

### 4.8 Background line 124: "places a small processing unit (PU) beside each DRAM bank ~\cite{..., lee2021hbmpim, ...}"

`reviews/bg_review_r2.md` records that HBM-PIM has one PU per two banks. I did not re-open the HBM-PIM paper in this pass; if that is right, "each bank" is slightly too strong for that citation.

### 4.9 Name clash

"Sieve: Scalable In-situ DRAM-based Accelerator Designs for Massively Parallel k-mer Matching" (ISCA 2021; already in the bib as `wu2021sieve`) is a DRAM PIM architecture with the same name, from the same group as Membrane (Wu, Skadron, Venkat).

---

## 5. Ranked list for the later sections

Within each topic, most relevant first. "(new)" means added in this pass; all other keys were already in `refs.bib`.

### A. Direct competitors: PIM for analytical databases (related work, motivation, evaluation)

1. **devic2026bank** (BLIMP, ISCA 2026). Closest work. Already has bitvector-returning select and semi-join kernels in the bank, a PIM data layout (PIMDT), and an end-to-end SSB evaluation with operator chaining. Sieve differs in host (GPU), in hardware (fixed-function lockstep unit, no core), and in how the semi-join is done (key-ordered layout, no hash table copied into each bank). BLIMP evaluates SSB only.
2. **shekar2026membrane** (TACO 2026). Bank-level filter unit that returns a bitmap, with all banks driven together. Its related-work section says "GPUs should be compatible with our Membrane-based cooperative processing approach". Sieve differs by doing joins without denormalization.
3. **kim2025darwin** (TETC 2025). GDDR6-based configuration, SIMD unit per bank, joins inside memory, 5.6% area, TPC-H. Currently not cited in the intro. See 4.2.
4. **tajdari2025jspim** (arXiv 2025). Join and select co-design, 2.1% area, SSB.
5. **lim2023pidjoin**, **lee2024spidjoin** (SIGMOD 2023/2024). Joins on UPMEM; they show the cost of cross-bank repartitioning that Sieve's layout avoids.
6. **frouzakis2025pimdal** (arXiv 2025). TPC-H operators on UPMEM, including sort-merge join.
7. **baumstark2023pim**, **baumstark2023adaptive**, **baumstark2023scan** (new), **jibril2024aggregation** (new), **bernhardt2023pimdb**. Query processing on UPMEM.
8. **drumond2017mondrian** (ISCA 2017). Argues for sequential-access (sort-based) operators next to memory. This is the same argument as Sieve's key-ordered layout.
9. **boroumand2022polynesia**, **zhao2025pushtap**, **kim2025nocap**. HTAP/OLTP on PIM; data-layout co-design.
10. **xi2015jafar** (JAFAR, DaMoN 2015). First select-in-memory accelerator that returns a bitmap.
11. **kepe2019dbpim**, **tome2018hipe** (new), **santos2022ndpoperators** (new). Selection and Bloom join in HMC / near-memory vector logic.
12. **lee2022axdimmdb** (new). Samsung and SAP database scans on AxDIMM.
13. Bulk-bitwise: **seshadri2017ambit**, **hajinazar2021simdram**, **perach2023bulkbitwise**, **perach2024pimdb**, **perach2023groupby**, **tokuda2026clutch**, **gao2019computedram** (new). Filters inside the cell array; a different design point (bit-serial, no row-buffer logic).
14. **wu2021sieve** (ISCA 2021). Name clash. See 4.9.

### B. Bank-level PIM hardware and GPU/NPU + PIM systems (background, design, methodology)

1. **lee2022gddr6aim**, **kwon2022aimsystem**, **kwon2023gddr6aim**, **he2020newton**, **kim2024aimhotchips**. The lockstep organization Sieve assumes.
2. **lee2021hbmpim**, **kwon2021hbmpim**, **kim2021aquaboltxl**, **kim2022aquaboltmicro**, **kim2023samsunghotchips**. HBM-PIM.
3. **cukurtas2025imprint** (MEMSYS 2025). GPU-hosted HBM-PIM with indirect addressing. The nearest "GPU host + PIM, not LLM" precedent.
4. **park2024attacc**, **heo2024neupims**, **seo2024ianus**, **yun2024duplex**, **kwon2026pimphony**, **kim2025pimba**, **chen2026p3llm**, **gu2025cent**. Accelerator + bank-level PIM for LLMs. They set the precedent for a GPU/NPU sharing work with PIM and for area budgets in HBM/GDDR.
5. **baek2024psyncpim** (ISCA 2024). What all-bank lockstep can and cannot do with data-dependent work.
6. **tian2024ndpbridge** (ISCA 2024). Cross-bank communication for per-bank cores; the cost Sieve avoids.
7. **devic2022topim**, **devaux2019upmem**, **gomezluna2022prim**, **hyun2024pathfinding** (new). General-purpose per-bank cores; source of BLIMP's 4% area number.
8. **cho2020chopim**, **gupta2025concurrent**, **lee2024pimmmu** (new). Host and PIM sharing memory; mode switching and transfer cost.
9. **pattnaik2016gpupim**, **hsieh2016tom**. Early GPU + PIM offloading (3D-stacked), with offload decisions.
10. **oconnor2017fgdram**, **chatterjee2017energy**, **jedec2024gddr7**, **jedec2022hbm3**, **jedec2023gddr6**, **luo2024ramulator2**. GPU memory organization, energy and timing.
11. **park2024cxlpnm** (new), **mutlu2022primer** (new), **oliveira2021damov**. Wider context.

### C. GPU analytics engines and operators (motivation, evaluation baselines)

1. **yogatama2026sirius**, **shanbhag2020crystal**, **nvidia2026cudf**. The baselines.
2. **hepkema2026instruction**. Must be addressed in motivation. See 4.1.
3. **wu2025gpujoins** (new), **wu2026eiger** (new), **sioulas2019hashjoin**, **rui2017equijoin** (new), **lutz2022triton** (new), **he2008gpujoin**. GPU joins; the cost Sieve's semi-join removes.
4. **junger2025bloomgpu** (new). GPU Bloom filters; the software alternative for semi-join filtering on the GPU.
5. **cao2023gpudb**, **kabic2025gpus**, **furst2017profiling**, **chu2020gpudbms**, **raza2020gpu** (new). Where time goes in GPU engines.
6. **lutz2020pump**, **li2025gpubeyond**, **yuan2025vortexdb**, **yogatama2022mordred** (new), **yogatama2024lancelot** (new), **boeschen2024golap** (new). GPU memory capacity and CPU-GPU data movement; supports the argument that denormalization costs capacity GPUs do not have.
7. **shanbhag2022tile**, **afroozeh2024fastlanesgpu**, **boffa2026tile**. Compressed columns on GPUs; they interact with fixed-width lanes.
8. **aramburu2025theseus**, **heavyai2026heavydb**, **blazingdb2026blazingsql**, **he2022tqp**, **funke2018pipelined**, **paul2016gpl** (new), **chrysogelos2019hetexchange** (new), **he2009gdb** (new), **yuan2013yinyang**, **bress2014gpudb**, **rosenfeld2023heterogeneous**. Other engines and surveys.

### D. Semi-join reduction, bitmap filters, FK-PK joins (design, related work)

1. **abadi2008columnrow** (new). Invisible join. Closest software ancestor of Sieve's execution model.
2. **yang2024predicate** (new), **zhao2025rpt** (new), **zhao2026bitmapfilters** (new). Semi-join pre-filtering of every table before joining. A reviewer from the database side will see Sieve as hardware for this.
3. **zhu2017lip** (new), **ding2020bitvector** (new), **kandula2019dip** (new). Bitvector filters on star schemas and how the optimizer costs them; relevant to the cost-based offload.
4. **bernstein1981semijoins** (new), **wang2025yannakakisplus** (new), **bekkers2025yannakakis** (new), **birler2024diamond** (new). Theory and modern engineering of semi-join passes.
5. **ives2008sip** (new), **neumann2009rdfjoin** (new), **shrinivas2013vertica** (new). Sideways information passing.
6. **oneil1995bitmapjoin** (new), **valduriez1987joinindices** (new), **oneil2009ssb**, **li2014widetable** (new). Star-join indices and denormalization.
7. **bloom1970spacetime** (new), **lang2019filters** (new). Filter structures.
8. **blanas2011hashjoin** (new), **balkesen2013hashjoin** (new), **schuh2016joins** (new), **albutiu2012sortmerge** (new), **leis2015job** (new), **boncz2017jcch**. Join algorithms, the sorted-input case, and benchmarks with skew and correlation.
9. **abadi2007materialization**. Late materialization (bitmap first, gather later).

### E. Near-data filtering and scan acceleration (related work)

1. **xu2020aquoman** (MICRO 2020), **korolija2022farview** (CIDR 2022). Offload of filters and parts of joins to storage or disaggregated memory.
2. **do2013smartssd** (new), **woods2014ibex** (new), **jo2016yoursql** (new), **gu2016biscuit** (new), **koo2017summarizer** (new), **istvan2017caribou** (new), **yang2021flexpushdowndb** (new). Selection pushdown to storage.
3. **li2013bitweaving**, **feng2015byteslice** (new), **willhalm2009simdscan** (new), **hentschel2018columnsketches** (new). Scan layouts; relevant to the fixed-lane, no-bit-packing choice.
4. **moerkotte1998sma**, **sun2014skipping**, **lang2016datablocks** (new), **sidirourgos2013imprints** (new), **kester2017scanprobe**. Data skipping and scan-vs-probe choice; a key-ordered layout also enables zone-map skipping, which a reviewer may ask to see as a baseline.
5. **wu2014q100**, **lisa2018scan**. Database accelerators.

### F. Data layout for PIM (design)

1. **devic2026bank** (PIMDT: per-bank column layout with relayout cost measured).
2. **zhao2025pushtap** (one storage format for PIM and host).
3. **ibrahim2024pimnast**, **baek2024psyncpim** (placing data so that all banks do equal work in lockstep).
4. **ailamaki2001pax**, **grund2010hyrise**, **alagiannis2014h2o**, **arulraj2016peloton**, **hankins2003morphing** (layout choice in CPU engines).
5. **albutiu2012sortmerge** (new), **neumann2009rdfjoin** (new), **valduriez1987joinindices** (new) (key order as a join accelerator).

### Novelty threats, in order

1. **BLIMP (devic2026bank)** already does in-bank semi-joins that return a bitvector, with a PIM-specific layout, end to end on SSB. Sieve's claim has to rest on "no core and no hash table, on GPU memory", with numbers.
2. **Darwin (kim2025darwin)** already targets GDDR6 timing with a small per-bank unit and in-memory joins at 5.6% area. It breaks the intro's "CPU + DDR" and "two strategies" framing.
3. **Membrane (shekar2026membrane)** already has the bank-level filter and bitmap output and says it is compatible with GPUs. A one-bit-per-record bitmap crossing the bus is not new.
4. **Hepkema et al. (hepkema2026instruction)** weakens the motivation on HBM GPUs: with enough bandwidth, cuDF kernels are compute-bound.
5. **Invisible join, LIP, predicate transfer, SQL Server bitmap filters** make "semi-join first, bitmap out, gather later" a known software plan. GPU Bloom filters (junger2025bloomgpu) are the software baseline to beat.
6. **JSPIM** has a lower stated area (2.1%) for join + select.
7. **Mondrian, PIMDAL, sort-merge joins**: sorted, sequential access as the PIM-friendly join is known; the new part is the bank-aligned tile and lockstep execution.
8. Web and arXiv searches on 2026-12-11 found no paper that puts database filters or joins into PIM in GPU memory (GDDR/HBM) with a GPU host. IMPRINT (GPU-hosted HBM-PIM) and the LLM systems are the nearest.
