#!/usr/bin/env python3
"""Sirius alone vs Sirius + PIM on the bare-bones, filter-only PU (compose_bb.py), in the style of plot_engines.py.
    /home/sai/aimdb/.venv/bin/python -I plot_bb.py   (reads ../results/tpch_bb_composed.csv)
writes ../results/plots/fig_tpch_bb_sirius.{png,svg}
"""
import csv, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plot_engines as pe                                    # noqa: E402

rows = [r for r in csv.DictReader(open(os.path.join(pe.RES, "tpch_bb_composed.csv"))) if r["timing"] == pe.TB]
R = {(r["query"], r["engine"], int(r["pim"])): r for r in rows}
pe.plot(R, "sirius", fn="fig_tpch_bb_sirius",
        cap="Sirius vs Sirius + PIM, filter-only PU, TPC-H SF10, no planning. Geomean {gm:.2f}×.")
