#!/usr/bin/env python3
"""Excalidraw drawing of the bare-bones, filter-only bank-level PU (phase 1), laid out like Fig. 7(a) of CENT
("PIM Is All You Need", ASPLOS'25): (a) one GDDR7 channel: global buffer, 4 bank groups x 4 banks, a PU per bank, the
256-bit global bus, per-bank storage; (b) zoom into one bank's PU: bound latch lo / hi, dual comparator (x >= lo and
x <= hi on the same 32 B word in one command, 256 bit-slices split into lanes of 8/16/32/64 b, MSB flip if signed),
per-lane AND + invert, slot placement (the n = 256/width lane bits go to mask bits [slot*n, slot*n+n)), mask op
SET / AND / OR, one 256-bit mask M (one bit per record of the row), read out per bank as a bitmap over PRD. Verified by
Fable (2026-11-20); M1 and ANDN dropped: an AND of two IN lists or an OR of AND groups (Q19) is a superset in the
bank plus a GPU recheck. No word register, no
count, no pack network, no FIFO, no aggregation. Every filter is lo <= x <= hi (+ invert); the planner sets the bounds.
Join unit (pim_exploration/notes/22_join_unit.md, added 2026-11-21) drawn beside the unchanged filter unit in (b): operand
register V (row word by PLD ROW or global-buffer set word by PLD GB), comparator C (row word op V, 3-bit operator; PCC),
optional set-select (PSEL), second mask M1 and whole-register mask combine (PMC). Touch points: a 3-to-1 result mux in
front of slot placement, a second write port into M, the GB -> V path. Area figures in the cost box are notes/22 8.3.
Black = global bus (constants from the global buffer); blue = local bus (32 B word from the bank).

    make_pim_unit_excalidraw.py  -> ../results/plots/pim_unit.excalidraw (open at excalidraw.com: File > Open),
                                    ../results/plots/pim_unit_preview.png (flat matplotlib preview of the same elements)
"""
import json, os, random

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "results", "plots")
random.seed(7)
E = []
BLUE, BLACK, GREY = "#1971c2", "#1e1e1e", "#868e96"
F_BANK, F_PU, F_GB, F_UNIT, F_HI, F_REG = "#a5d8ff", "#ffd8a8", "#d0bfff", "#fff3bf", "#ffc9c9", "#b2f2bb"


def base(t, x, y, w, h, **kw):
    e = dict(id=f"e{len(E)}", type=t, x=x, y=y, width=w, height=h, angle=0, strokeColor=kw.get("stroke", BLACK),
             backgroundColor=kw.get("fill", "transparent"), fillStyle="solid", strokeWidth=kw.get("sw", 1),
             strokeStyle=kw.get("style", "solid"), roughness=1, opacity=100, groupIds=[], frameId=None,
             roundness={"type": 3} if t == "rectangle" and kw.get("round", True) else None,
             seed=random.randint(1, 2 ** 31), version=1, versionNonce=random.randint(1, 2 ** 31), isDeleted=False,
             boundElements=None, updated=1, link=None, locked=False)
    E.append(e)
    return e


def text(x, y, s, size=16, align="center", color=BLACK, w=None):
    lines = s.split("\n")
    w = w or max(len(l) for l in lines) * size * 0.55
    h = len(lines) * size * 1.25
    e = base("text", x - (w / 2 if align == "center" else 0), y - h / 2, w, h, stroke=color)
    e.update(text=s, fontSize=size, fontFamily=1, textAlign=align, verticalAlign="middle", containerId=None,
             originalText=s, lineHeight=1.25, autoResize=True)
    return e


def rect(x, y, w, h, label=None, fill="transparent", size=16, stroke=BLACK, style="solid", lcolor=BLACK, sw=1,
         round=True):
    r = base("rectangle", x, y, w, h, fill=fill, stroke=stroke, style=style, sw=sw, round=round)
    if label:
        text(x + w / 2, y + h / 2, label, size=size, color=lcolor)
    return r


def ellipse(cx, cy, r, label=None, fill="#ffffff", size=18):
    base("ellipse", cx - r, cy - r, 2 * r, 2 * r, fill=fill)
    if label:
        text(cx, cy, label, size=size)


def line(pts, color=BLACK, arrow=True, style="solid", sw=1):
    x0, y0 = pts[0]
    rel = [[px - x0, py - y0] for px, py in pts]
    xs, ys = [p[0] for p in rel], [p[1] for p in rel]
    e = base("arrow" if arrow else "line", x0, y0, max(xs) - min(xs), max(ys) - min(ys), stroke=color, style=style,
             sw=sw)
    e.update(points=rel, lastCommittedPoint=None, startBinding=None, endBinding=None, startArrowhead=None,
             endArrowhead="arrow" if arrow else None, elbowed=False)
    return e


# ------------------------------------------------------------------ legend
OUTC = "#2f9e44"
line([(20, 20), (70, 20)], BLACK)
text(80, 20, "Global bus (constants)", size=14, align="left", w=180)
line([(270, 20), (320, 20)], BLUE)
text(330, 20, "Local bus from bank (32 B word)", size=14, align="left", color=BLUE, w=250)
line([(590, 20), (640, 20)], OUTC)
text(650, 20, "Result to GPU (PRD over DQ)", size=14, align="left", color=OUTC, w=240)


def hline_hop(y, x0, x1, hops, color, sw=1, arrow=False, tail=None):
    """Horizontal wire from x0 to x1 that jumps over vertical wires at the x positions in hops; tail = extra points."""
    pts = [(x0, y)]
    for h in sorted(hops):
        pts += [(h - 8, y), (h - 5, y - 7), (h + 5, y - 7), (h + 8, y)]
    pts.append((x1, y))
    pts += tail or []
    return line(pts, color, arrow=arrow, sw=sw)


# ------------------------------------------------------------------ (a) channel
F_JOIN = "#c3fae8"
rect(10, 50, 520, 470, fill="transparent", sw=2)
rect(30, 70, 480, 40, "Global buffer: word 0 = bounds lo / hi; words 1-63 = set words\n(written by the host)",
     fill=F_GB, size=13)
rect(60, 150, 420, 300, sw=1)
text(75, 168, "Bank group 0 ~ 3", size=15, align="left", w=140)
bx = [80, 180, 280, 380]
for i, x in enumerate(bx):
    rect(x, 190, 80, 42, f"Bank {i}", fill=F_BANK, size=15)
    rect(x, 250, 80, 42, "PU", fill=F_PU, size=15)
line([(270, 110), (270, 330)], BLACK, arrow=False, sw=2)
line([(120, 330), (420, 330)], BLACK, arrow=False, sw=2)
for x in bx:
    line([(x + 40, 330), (x + 40, 294)], BLACK)
text(310, 345, "256 b bus", size=14)
for x in bx:
    line([(x + 40, 232), (x + 40, 248)], BLUE)
# result path: each PU -> DQ, one bank per PRD
line([(80, 280), (40, 280), (40, 545)], OUTC, sw=2)
hline_hop(312, 40, 400, [x + 40 for x in bx], OUTC)
for x in bx:
    line([(x + 20, 292), (x + 20, 312)], OUTC, arrow=False)
text(105, 545, "DQ -> GPU", size=14, color=OUTC)
text(270, 405, "16 banks per channel (4 groups x 4).\nPCMP, PLD, PCC, PSEL, PMC: all 16 in lockstep;\n"
     "PRD: one bank at a time", size=14)
text(270, 490, "(a) GDDR7-PIM channel", size=18)
rect(372, 182, 96, 118, style="dashed", stroke=GREY)
line([(468, 182), (600, 60)], GREY, arrow=False, style="dashed")
line([(468, 300), (600, 795)], GREY, arrow=False, style="dashed")

# ------------------------------------------------------------------ per-bank storage and area
rect(10, 580, 520, 300, fill="#f8f9fa")
text(270, 600, "Per-bank cost (estimate, not synthesized)", size=16)
rows = [("Filter unit: bound latch lo / hi + mask M", "16 + 32 B"),
        ("   logic (comparators A, B, muxes, mask op)", "~5-7 K gates"),
        ("Join unit: V + M1", "32 + 32 B"),
        ("   core (C, operator, PMC, result mux)", "~9.5-11 K g-eq"),
        ("   set-select, optional (32 x 256-to-1)", "~20 K g-eq")]
for k, (a_, b_) in enumerate(rows):
    text(30, 626 + 21 * k, a_, size=13, align="left", w=330)
    text(372, 626 + 21 * k, b_, size=13, align="left", w=150)
line([(30, 734), (510, 734)], GREY, arrow=False)
for k, (a_, b_) in enumerate([("Die share: filter unit", "0.7-5 % (1.8 %)"), ("   + join core", "1-7 % (2.3 %)"),
                              ("   + set-select", "1.7-12 % (4.3 %)"), ("   all three", "3.4-25 % (~8.5 %)")]):
    text(30, 750 + 20 * k, a_, size=13, align="left", w=330)
    text(372, 750 + 20 * k, b_, size=13, align="left", w=150)
text(30, 845, "Range: 40-90 nm-class periphery, 45-75 mm2 die; (central). No SRAM.\n"
     "Command fields (not stored): PCMP width, signed, invert, mask op, slot;\nPCC adds a 3 b operator; PMC dest, src, invert, op",
     size=11, align="left", w=480, color=GREY)

# ------------------------------------------------------------------ (b) one PU: filter unit + join unit
X0 = 600
rect(X0 + 20, 50, 600, 80, fill=F_BANK)                              # cell array
for k in range(1, 4):
    line([(X0 + 20, 50 + 20 * k), (X0 + 620, 50 + 20 * k)], "#74c0fc", arrow=False)
for k in range(1, 16):
    line([(X0 + 20 + 37.5 * k, 50), (X0 + 20 + 37.5 * k, 130)], "#74c0fc", arrow=False)
rect(X0 + 20 + 37.5 * 3, 90, 37.5, 20, fill=F_HI, round=False)     # open row, word j
text(X0 + 320, 38, "Bank cell array (open row, word j highlighted)", size=13, color=GREY)
rect(X0 + 20, 145, 290, 34, "Bank I/O: 32 B word = 256 b", fill="#e9ecef", size=14)
line([(X0 + 165, 130), (X0 + 165, 143)], BLUE)

rect(X0, 205, 1100, 590, fill=F_PU, sw=2)
text(X0 + 320, 780, "Filter unit (unchanged): PWGB, PCMP", size=14)

# bound latch, loaded from the global buffer by PWGB over the global bus (hops over the word line)
rect(X0 + 330, 225, 290, 44, "Bound latch lo / hi (2 x 64 b)\nloaded by PWGB from GB word 0", fill=F_REG,
     size=12)
hline_hop(195, X0 - 40, X0 + 475, [X0 + 165], BLACK, sw=2, arrow=True, tail=[(X0 + 475, 223)])
text(X0 - 20, 183, "GB", size=13)

# word to both comparators (same word, same command); the blue branch hops over the lo wire
line([(X0 + 165, 179), (X0 + 165, 328)], BLUE)
hline_hop(305, X0 + 165, X0 + 420, [X0 + 250], BLUE, arrow=True, tail=[(X0 + 420, 328)])
text(X0 + 335, 293, "same word", size=12, color=BLUE)
line([(X0 + 380, 269), (X0 + 380, 285), (X0 + 250, 285), (X0 + 250, 328)], BLACK)
text(X0 + 262, 274, "lo", size=12)
line([(X0 + 560, 269), (X0 + 560, 328)], BLACK)
text(X0 + 575, 300, "hi", size=12)


def comparator(x, label, w=290, n=32, y=330, h=72):
    rect(x, y, w, h, fill="#ffffff")
    text(x + w / 2, y + 14, label, size=13)
    SW = 6
    pitch = (w - 20) / n
    for k in range(n):
        rect(x + 10 + k * pitch, y + 30, SW, 30, fill=F_UNIT, round=False)
    for k in range(n - 1):                                      # every seam is a link; width opens or closes it
        line([(x + 10 + k * pitch + SW - 1, y + 45), (x + 10 + (k + 1) * pitch + 1, y + 45)], "#e03131", arrow=False,
             sw=2)


comparator(X0 + 20, "A: x >= lo")
comparator(X0 + 330, "B: x <= hi")
text(X0 + 320, 414, "256 bit-slices each (drawn 32); red carry links form 8 / 16 / 32 / 64 b lanes; MSB flip if signed",
     size=11, color=GREY)

# per-lane AND + invert
rect(X0 + 20, 435, 600, 38, "Per-lane AND, then invert (optional NOT): n = 256 / width result bits", fill=F_UNIT,
     size=13)
line([(X0 + 165, 402), (X0 + 165, 433)], BLACK)
line([(X0 + 475, 402), (X0 + 475, 433)], BLACK)
# result mux (touch point 1): filter / C / set-select, in front of slot placement
rect(X0 + 170, 490, 300, 38, "Result mux (3-to-1): filter / C / set-select", fill="#ffffff", size=13)
line([(X0 + 320, 473), (X0 + 320, 488)], BLACK)
# slot placement
rect(X0 + 20, 545, 600, 44, "Slot placement: the n bits go to mask bits [slot * n, slot * n + n);\n"
     "the other mask bits hold (1 bit per record, any column width)", fill=F_UNIT, size=13)
line([(X0 + 320, 528), (X0 + 320, 543)], BLACK)
# mask op
rect(X0 + 20, 605, 600, 38, "Mask op on the window: SET / AND / OR", fill=F_UNIT, size=13)
line([(X0 + 320, 589), (X0 + 320, 603)], BLACK)
# mask
rect(X0 + 140, 660, 360, 40, "Mask M (256 b = 256 records of the row)", fill=F_REG, size=13)
line([(X0 + 320, 643), (X0 + 320, 658)], BLACK)
line([(X0 + 500, 680), (X0 + 630, 680), (X0 + 630, 624), (X0 + 622, 624)], BLACK)   # M back as the op's operand
text(X0 + 25, 711, "kept across row switches", size=12, color=GREY, align="left", w=170)
# PRD out
rect(X0 + 20, 725, 420, 36, "PRD (per bank, 16 per row step): M as a 32 B bitmap", fill="#e9ecef", size=13)
line([(X0 + 230, 700), (X0 + 230, 723)], BLACK)
line([(X0 + 100, 761), (X0 + 100, 820)], OUTC, sw=2)
text(X0 + 112, 820, "DQ -> GPU", size=13, color=OUTC, align="left", w=80)

# ---- join unit (right): V, comparator C + operator select, set-select, M1, mask combine
J = X0 + 660                                                          # 1260
rect(J, 225, 420, 540, fill=F_JOIN, sw=1)
text(J + 240, 748, "Join unit: PLD ROW, PLD GB, PCC, PSEL, PMC", size=14)
# row word (blue) from the bank I/O; hops over the global bus
line([(X0 + 310, 162), (J + 40, 162), (J + 40, 188)], BLUE, arrow=False)
line([(J + 40, 188), (J + 33, 195), (J + 40, 202), (J + 40, 328)], BLUE)
text(J + 52, 150, "row word X", size=12, color=BLUE, align="left", w=90)
# global buffer word (black) to V, continuing the global bus
line([(X0 + 475, 195), (J + 300, 195), (J + 300, 248)], BLACK, sw=2)
text(J + 308, 237, "set word (PLD GB)", size=11, align="left", w=110)
# V
rect(J + 80, 250, 320, 40, "V operand register (256 b)\nPLD ROW: row word  |  PLD GB: GB word", fill=F_REG, size=12)
line([(J + 40, 270), (J + 78, 270)], BLUE)
# comparator C and operator select
comparator(J + 15, "C: X vs V (lt, eq)", w=200, n=16)
line([(J + 190, 290), (J + 190, 328)], BLACK)
text(J + 202, 316, "V", size=12, align="left", w=14)
rect(J + 15, 418, 200, 38, "Operator (3 b):\n=  !=  <  <=  >  >=", fill=F_UNIT, size=12)
line([(J + 115, 402), (J + 115, 416)], BLACK)
# set-select (optional): bytes of X index the 256-bit set in V
hline_hop(312, J + 40, J + 300, [J + 190], BLUE, arrow=True, tail=[(J + 300, 328)])
line([(J + 360, 290), (J + 360, 328)], BLACK)
text(J + 372, 316, "V", size=12, align="left", w=14)
rect(J + 230, 330, 180, 126, "Set-select\n(optional)\n32 x 256-to-1:\nR[i] = V[byte i of X]\n(PSEL)", fill="#ffffff",
     size=12, style="dashed")
# results to the result mux in the filter unit
line([(J + 115, 456), (J + 115, 500), (X0 + 472, 500)], BLACK)
hline_hop(518, J + 320, X0 + 472, [J + 115], BLACK, arrow=True)
line([(J + 320, 456), (J + 320, 518)], BLACK, arrow=False)
text(J + 175, 488, "C result (PCC)", size=11, w=100)
text(J + 330, 488, "set result (PSEL)", size=11, align="left", w=90)
# mask combine and M1
rect(J + 15, 630, 395, 40, "Mask combine (PMC), whole 256 b: dest M / M1;\nsrc M / M1 / V, invert; SET / AND / OR",
     fill=F_UNIT, size=12)
rect(J + 140, 690, 180, 34, "M1 (256 b)", fill=F_REG, size=13)
line([(J + 200, 670), (J + 200, 688)], BLACK)
line([(J + 260, 690), (J + 260, 672)], BLACK)
# V as a PMC source (a bitmap column, or a set)
line([(J + 400, 270), (J + 412, 270), (J + 412, 600), (J + 380, 600), (J + 380, 628)], BLACK)
# M as a PMC source, and PMC writing all of M (touch point 2: second write port)
line([(X0 + 630, 680), (J - 5, 680), (J - 5, 650), (J + 13, 650)], BLACK)
line([(J + 40, 670), (J + 40, 713), (X0 + 450, 713), (X0 + 450, 702)], BLACK)
text(X0 + 555, 726, "PMC writes all 256 b of M", size=11, w=150)

text(X0 + 550, 840, "(b) PU in each bank: filter unit (left) + separate join unit (right, its own commands)", size=18)

doc = dict(type="excalidraw", version=2, source="https://excalidraw.com", elements=E,
           appState=dict(viewBackgroundColor="#ffffff", gridSize=None), files={})
os.makedirs(OUT, exist_ok=True)
json.dump(doc, open(os.path.join(OUT, "pim_unit.excalidraw"), "w"), indent=1)

# ------------------------------------------------------------------ flat preview (layout check only)
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Ellipse, FancyBboxPatch, Rectangle as R

fig, ax = plt.subplots(figsize=(17, 8.8))
for e in E:
    st = "--" if e["strokeStyle"] == "dashed" else "-"
    if e["type"] == "rectangle":
        ax.add_patch(R((e["x"], e["y"]), e["width"], e["height"], fc=e["backgroundColor"] if e["backgroundColor"] !=
                       "transparent" else "none", ec=e["strokeColor"], ls=st, lw=e["strokeWidth"]))
    elif e["type"] == "ellipse":
        ax.add_patch(Ellipse((e["x"] + e["width"] / 2, e["y"] + e["height"] / 2), e["width"], e["height"],
                             fc=e["backgroundColor"], ec=e["strokeColor"]))
    elif e["type"] in ("line", "arrow"):
        xs = [e["x"] + p[0] for p in e["points"]]
        ys = [e["y"] + p[1] for p in e["points"]]
        ax.plot(xs, ys, color=e["strokeColor"], ls=st, lw=e["strokeWidth"])
        if e["type"] == "arrow":
            ax.annotate("", xy=(xs[-1], ys[-1]), xytext=(xs[-2], ys[-2]),
                        arrowprops=dict(arrowstyle="->", color=e["strokeColor"]))
    elif e["type"] == "text":
        ha = {"center": "center", "left": "left"}[e["textAlign"]]
        x = e["x"] + (e["width"] / 2 if ha == "center" else 0)
        ax.text(x, e["y"] + e["height"] / 2, e["text"], ha=ha, va="center", fontsize=e["fontSize"] * 0.62,
                color=e["strokeColor"])
ax.set_xlim(0, 1720)
ax.set_ylim(895, 0)
ax.set_aspect("equal")
ax.axis("off")
fig.savefig(os.path.join(OUT, "pim_unit_preview.png"), dpi=110, bbox_inches="tight")
print("wrote", os.path.join(OUT, "pim_unit.excalidraw"), len(E), "elements")
