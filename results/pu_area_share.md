# PU area and power, and its share of a GDDR7 bank

Synthesis (rtl/syn/saed14_v1/README.md, config all_x1 = filter + join + set-select + X register):
SAED14 RVT TT 0.8 V, 2.284 ns (438 MHz, one 4-tCK slot). Area 6,279.1 um^2 (20.2 K GE), power 1.79 mW
(random stimulus, no clock gating, ideal clock: pessimistic for power). Filter-only (filter_x0): 1,264.5 um^2, 0.50 mW.
64 PUs (one per bank of the modeled 16 Gb device): 114.6 mW.

## To a DRAM process (Pimba's method)
Pimba (Kim et al., MICRO 2025, Sec. 6.1) scales logic area to 10 nm with ideal K^2 and multiplies by 10 because
"memory processes are 10x less dense"; UPMEM (Devaux, Hot Chips 31, slide 9): "Logic 10 times less dense vs. ASIC
process". 14 nm -> 10 nm: x (10/14)^2 = 0.510; then x10.
- Full PU: 6,279.1 um^2 x 0.510 x 10 = 0.0320 mm^2
- Filter-only: 0.0065 mm^2

## Share of a GDDR7 bank
Bank = 16 Gb / 64 banks = 256 Mb (the modeled device). Die area per bank = 0.25 Gb / bit density.
GDDR7 bit densities (SemiAnalysis, ISSCC 2026 report; secondary source):

| Node | Gb/mm^2 | mm^2 per bank | Full PU | Filter-only |
|---|---:|---:|---:|---:|
| Samsung 1z | 0.192 | 1.302 | 2.5 % | 0.5 % |
| Samsung 1b | 0.309 | 0.809 | **4.0 %** | 0.8 % |
| SK hynix 1c | 0.412 | 0.607 | 5.3 % | 1.1 % |

Caveat: TechInsights reports Samsung's 16 Gb GDDR7 package as two 8 Gb dies with 16 banks each, i.e. 512 Mb banks.
With 512 Mb banks the shares halve. 256 Mb is the conservative (larger) figure.

## Same accounting as Pimba Table 3 (reference)
Pimba's denominator: 0.092 / 0.134 = 0.687 mm^2 per two HBM banks. Full PU per bank: 0.0320 / 0.3435 = 9.3 %
(filter-only 1.9 %); Pimba reports 11.8 % for the HBM-PIM unit and 13.4 % for Pimba's unit (one per two banks).

## Not available
No GDDR7 die area, GDDR6-AiM die/PU gate count, HBM-PIM PCU area or modern DRAM bank area is public in anything read.
AiM's PU is 0.19 mm^2 per bank (ISSCC 2022 slide, via the ETH ISVLSI'22 deck), but with no gate count.
