#!/usr/bin/env python3
"""Paper figure of the per-bank PU, drawn in the style of Darwin's BGPU figure (Fig. 7, arXiv 2305.13970): plain
boxes, sans-serif labels, sizes in brackets, a control block on the left and a datapath block on the right with the
operator units side by side (Filter Unit, Join Unit), shared output path below.

(a) one channel: one Command Decoder and one Global Buffer per channel, driving the 16 per-bank PUs over the control
lines and the 256b bus. (b) the PU, wired as specified in tpch/NOTES.md ("Units, per bank") and notes/22 3.1-3.2:
row word X goes to comparators A / B, C, set-select and V; one load command fills the Bound Register (lo | hi) and the
6-bit Config Register (size, sign, inv., op; decision of 2026-11-23) from one Global Buffer word; V loads from X or the
Global Buffer; result mux -> slot select -> mask logic -> M -> PRD; mask combine reads / writes all of M and M1, source
V. The Ctrl. lines reach every block; only their entry is drawn.

    make_pu_figure_excalidraw.py -> ../results/plots/pu_figure.excalidraw (excalidraw.com: File > Open),
                                    ../results/plots/pu_figure_preview.png (flat preview of the same elements)
"""
import json, os, random

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "results", "plots")
random.seed(11)
E = []
K = "#1e1e1e"
UNIT, CTRL, OPT = "#dbe4f0", "#c9d6ea", "#f1f3f5"


OFF = 0


def base(t, x, y, w, h, **kw):
    x += OFF
    e = dict(id=f"e{len(E)}", type=t, x=x, y=y, width=w, height=h, angle=0, strokeColor=kw.get("stroke", K),
             backgroundColor=kw.get("fill", "transparent"), fillStyle="solid", strokeWidth=kw.get("sw", 1),
             strokeStyle=kw.get("style", "solid"), roughness=0, opacity=100, groupIds=[], frameId=None,
             roundness={"type": 3} if t == "rectangle" and kw.get("round") else None,
             seed=random.randint(1, 2 ** 31), version=1, versionNonce=random.randint(1, 2 ** 31), isDeleted=False,
             boundElements=None, updated=1, link=None, locked=False)
    E.append(e)
    return e


def text(x, y, s, size=15, align="center", w=None):
    lines = s.split("\n")
    w = w or max(len(l) for l in lines) * size * 0.56
    h = len(lines) * size * 1.25
    e = base("text", x - (w / 2 if align == "center" else 0), y - h / 2, w, h)
    e.update(text=s, fontSize=size, fontFamily=2, textAlign=align, verticalAlign="middle", containerId=None,
             originalText=s, lineHeight=1.25, autoResize=True)
    return e


def box(x, y, w, h, label=None, fill="transparent", size=15, style="solid", sw=1, round=False, ly=None):
    base("rectangle", x, y, w, h, fill=fill, style=style, sw=sw, round=round)
    if label:
        text(x + w / 2, ly if ly is not None else y + h / 2, label, size=size)


def reg(x, y, w, h, label, cells=8, size=14):
    """Register drawn with cells at both ends and the label in the middle (Darwin style)."""
    box(x, y, w, h, fill="#ffffff")
    cw = w / cells
    half = len(label) * size * 0.56 / 2 + 8                      # keep the dividers clear of the label
    for i in (1, 2, cells - 2, cells - 1):
        cx = x + cw * i
        if 0 < i < cells and abs(cx - (x + w / 2)) > half:
            line([(cx, y), (cx, y + h)], arrow=False)
    text(x + w / 2, y + h / 2, label, size=size)


def line(pts, arrow=True, style="solid", sw=1, both=False):
    x0, y0 = pts[0]
    rel = [[px - x0, py - y0] for px, py in pts]
    xs, ys = [p[0] for p in rel], [p[1] for p in rel]
    e = base("arrow" if arrow else "line", x0 + min(xs), y0 + min(ys), max(xs) - min(xs), max(ys) - min(ys),
             style=style, sw=sw)
    e["x"], e["y"] = x0 + OFF, y0
    e.update(points=rel, lastCommittedPoint=None, startBinding=None, endBinding=None, startArrowhead=None,
             endArrowhead="arrow" if arrow else None, elbowed=False)
    if both:
        e["startArrowhead"] = "arrow"
    return e


def trap(x, y, w, h, label, inset=14, size=15, down=True):
    """Trapezoid (mux / comparator): wide side on top when down=True."""
    if down:
        pts = [(x, y), (x + w, y), (x + w - inset, y + h), (x + inset, y + h), (x, y)]
    else:
        pts = [(x + inset, y), (x + w - inset, y), (x + w, y + h), (x, y + h), (x + inset, y)]
    line(pts, arrow=False)
    text(x + w / 2, y + h / 2, label, size=size)


def dot(x, y):
    base("ellipse", x - 3, y - 3, 6, 6, fill=K)


# ================================================================== (a) channel
box(0, 0, 580, 760, sw=2)
text(290, 24, "Channel", size=19)
box(30, 50, 240, 60, "Command Decoder", fill=CTRL, size=15)
line([(150, -50), (150, 50)])
text(150, -64, "PIM CMD (from memory controller)", size=14)
box(310, 50, 240, 60, "Global Buffer (2KB)", fill=OPT, size=15)
line([(430, -50), (430, 50)])
text(430, -64, "write (from GPU)", size=14)
TX = [40, 170, 300, 430]
ROWS = [190, 320, 450, 580]
line([(60, 110), (60, ROWS[-1] - 12)], arrow=False, style="dashed")          # control trunk
line([(520, 110), (520, 130), (560, 130), (560, ROWS[-1] - 22)], arrow=False)  # 256b bus trunk
for r in ROWS:
    line([(60, r - 12), (TX[-1] + 80, r - 12)], arrow=False, style="dashed")
    line([(560, r - 22), (TX[0] + 30, r - 22)], arrow=False)
    for x in TX:
        box(x, r, 110, 36, "PU", fill=UNIT, size=14)
        box(x, r + 46, 110, 50, "Bank", fill="#ffffff", size=14)
        line([(x + 55, r + 46), (x + 55, r + 36)])
        line([(x + 30, r - 22), (x + 30, r)])
        line([(x + 80, r - 12), (x + 80, r)], style="dashed")
text(290, 700, "16 banks (4 bank groups x 4), one PU per bank", size=14)
line([(150, 728), (190, 728)], arrow=False)
text(215, 728, "256b bus from Global Buffer", size=12, align="left", w=180)
line([(150, 748), (190, 748)], arrow=False, style="dashed")
text(215, 748, "Ctrl. from Command Decoder", size=12, align="left", w=180)
text(290, 830, "(a) Channel", size=18)
# zoom lines to panel (b)
line([(540, 580), (800, 0)], arrow=False, style="dashed")
line([(540, 616), (800, 760)], arrow=False, style="dashed")

# ================================================================== (b) processing unit
# Wired as specified: tpch/NOTES.md "Units, per bank" (filter unit) and pim_exploration/notes/22 3.1-3.2 (join unit).
# Ctrl. (the decoded command) reaches every block; only its entry is drawn, as in Darwin's figures.
OFF = 800
box(0, 0, 1130, 760, sw=2)
text(110, 24, "Processing Unit", size=19)
text(565, 830, "(b) Processing Unit (one per bank)", size=18)

# --- inputs: Ctrl. (dashed), row word X from the bank, 256b bus from the Global Buffer
line([(-40, 62), (1040, 62)], style="dashed")
text(560, 48, "Ctrl. (decoded PIM command, to all blocks)", size=13)
line([(600, -40), (600, 105)], arrow=False)
text(690, -28, "Bank I/O (32B)", size=14)
line([(20, 105), (1000, 105)], arrow=False)                 # row word X bus
text(650, 89, "row word X", size=13)
line([(-40, 145), (1040, 145)], arrow=False)                # Global Buffer bus
text(75, 128, "Global Buffer (256b)", size=13)
dot(600, 105)

# --- registers, all loaded from the Global Buffer bus by one load command
box(40, 185, 130, 40, "lo (8B)", fill="#ffffff", size=14)
box(170, 185, 130, 40, "hi (8B)", fill="#ffffff", size=14)
text(170, 240, "Bound Register", size=13)
line([(105, 145), (105, 185)])
dot(105, 145)
line([(235, 145), (235, 185)])
dot(235, 145)
box(330, 185, 150, 40, "Config (6b)", fill="#ffffff", size=14)
text(405, 240, "size, sign, inv., op", size=13)
line([(405, 145), (405, 185)])
dot(405, 145)
# vector register V: loaded from the row word X or from the Global Buffer
trap(790, 160, 120, 22, "", inset=10)
line([(820, 105), (820, 160)])
dot(820, 105)
line([(880, 145), (880, 160)])
dot(880, 145)
box(760, 195, 260, 40, "Vector Register V (32B)", fill="#ffffff", size=14)
line([(850, 182), (850, 195)])

# --- Filter Unit
box(20, 265, 370, 200, fill=UNIT, round=True)
text(240, 282, "Filter Unit", size=17)
trap(40, 320, 150, 40, "Cmp. (x ≥ lo)", inset=16, size=14)
trap(215, 320, 150, 40, "Cmp. (x ≤ hi)", inset=16, size=14)
line([(20, 105), (8, 105), (8, 300), (150, 300), (150, 320)])      # X into both comparators
dot(150, 300)
line([(150, 300), (250, 300), (250, 320)])
line([(75, 225), (75, 320)])                                         # lo
line([(280, 225), (280, 268)], arrow=False)                          # hi
line([(280, 268), (330, 268), (330, 320)])
box(110, 390, 190, 34, "AND, NOT", fill="#ffffff", size=14)
line([(115, 360), (115, 375), (160, 375), (160, 390)])
line([(290, 360), (290, 375), (250, 375), (250, 390)])
text(205, 448, "lanes: 8 / 16 / 32 / 64b", size=13)
line([(205, 424), (205, 435)], arrow=False)
line([(205, 461), (205, 505)])
text(235, 488, "1b*n", size=13)

# --- Join Unit
box(420, 265, 690, 200, fill=UNIT, round=True)
text(765, 282, "Join Unit", size=17)
trap(450, 320, 160, 40, "Cmp. (X vs V)", inset=16, size=14)
box(470, 380, 120, 30, "Operator", fill="#ffffff", size=13)
box(640, 315, 165, 50, "Set Select", fill=OPT, style="dashed", size=14)
line([(490, 105), (490, 320)])                                       # X into Cmp.
dot(490, 105)
line([(680, 105), (680, 315)])                                       # X into Set Select
dot(680, 105)
line([(900, 235), (900, 298)], arrow=False)                          # V into Cmp. and Set Select
line([(900, 298), (575, 298), (575, 320)])
dot(770, 298)
line([(770, 298), (770, 315)])
line([(530, 360), (530, 380)])
line([(530, 410), (530, 505)])
text(560, 488, "1b*n", size=13)
line([(722, 365), (722, 505)])
text(752, 488, "1b*32", size=13)
# M1 and the whole-register mask combine (sources M, M1, V)
box(860, 330, 230, 40, "Mask Combine", fill="#ffffff", size=14)
box(860, 405, 230, 34, "M1 (256b)", fill="#ffffff", size=14)
line([(900, 298), (950, 298), (950, 330)])
dot(900, 298)
line([(975, 370), (975, 405)], both=True)

# --- shared path: result mux, slot select, mask logic, mask register M, read-out
trap(140, 505, 660, 30, "Result Mux", inset=18)
box(200, 560, 540, 30, "Slot Select", fill="#ffffff", size=15)
box(200, 610, 540, 30, "Mask Logic (SET / AND / OR)", fill="#ffffff", size=15)
box(200, 662, 540, 34, "Mask Register M (256b)", fill="#ffffff", size=14)
line([(470, 535), (470, 560)])
line([(470, 590), (470, 610)])
line([(470, 640), (470, 662)])
line([(200, 679), (180, 679), (180, 625), (200, 625)])              # M read back by the mask logic
line([(1090, 350), (1110, 350), (1110, 685), (740, 685)], both=True)  # Mask Combine reads / writes all of M
line([(470, 696), (470, 800)])
text(560, 790, "PRD: DQ (to GPU)", size=14)

doc = dict(type="excalidraw", version=2, source="https://excalidraw.com", elements=E,
           appState=dict(viewBackgroundColor="#ffffff", gridSize=None), files={})
os.makedirs(OUT, exist_ok=True)
json.dump(doc, open(os.path.join(OUT, "pu_figure.excalidraw"), "w"), indent=1)

# ------------------------------------------------------------------ flat preview (layout check only)
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Ellipse, Rectangle as R

fig, ax = plt.subplots(figsize=(19, 9.5))
for z, e in enumerate(E):
    st = "--" if e["strokeStyle"] == "dashed" else "-"
    if e["type"] == "rectangle":
        ax.add_patch(R((e["x"], e["y"]), e["width"], e["height"], fc=e["backgroundColor"] if e["backgroundColor"] !=
                       "transparent" else "none", ec=e["strokeColor"], ls=st, lw=e["strokeWidth"], zorder=z))
    elif e["type"] == "ellipse":
        ax.add_patch(Ellipse((e["x"] + e["width"] / 2, e["y"] + e["height"] / 2), e["width"], e["height"],
                             fc=e["backgroundColor"], ec=e["strokeColor"], zorder=z))
    elif e["type"] in ("line", "arrow"):
        xs = [e["x"] + p[0] for p in e["points"]]
        ys = [e["y"] + p[1] for p in e["points"]]
        ax.plot(xs, ys, color=e["strokeColor"], ls=st, lw=e["strokeWidth"], zorder=z)
        if e["type"] == "arrow" and len(xs) > 1 and (xs[-1], ys[-1]) != (xs[-2], ys[-2]):
            ax.annotate("", xy=(xs[-1], ys[-1]), xytext=(xs[-2], ys[-2]),
                        arrowprops=dict(arrowstyle="-|>", color=e["strokeColor"], lw=1), zorder=z)
        if e.get("startArrowhead"):
            ax.annotate("", xy=(xs[0], ys[0]), xytext=(xs[1], ys[1]),
                        arrowprops=dict(arrowstyle="-|>", color=e["strokeColor"], lw=1), zorder=z)
    elif e["type"] == "text":
        ha = {"center": "center", "left": "left"}[e["textAlign"]]
        x = e["x"] + (e["width"] / 2 if ha == "center" else 0)
        ax.text(x, e["y"] + e["height"] / 2, e["text"], ha=ha, va="center", fontsize=e["fontSize"] * 0.62,
                color=e["strokeColor"], family="DejaVu Sans", zorder=z)
ax.set_xlim(-20, 1950)
ax.set_ylim(860, -85)
ax.set_aspect("equal")
ax.axis("off")
fig.savefig(os.path.join(OUT, "pu_figure_preview.png"), dpi=120, bbox_inches="tight")
print("wrote", os.path.join(OUT, "pu_figure.excalidraw"), len(E), "elements")
