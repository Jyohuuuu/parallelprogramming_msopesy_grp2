"""Benchmark table image for slide 13 of the MP2 deck (same style as the MP1 table).

Usage:
    python make_bench_table.py                     # placeholder with dashes
    python make_bench_table.py <folder>            # reads benchmark_results.csv and
                                                   # benchmark_runs.csv from run_benchmark.py
Writes bench_table.png next to this script. The fastest configuration is highlighted.
"""

import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

W, H = 1444, 1020
MONO = "C:/Windows/Fonts/consola.ttf"
MONO_B = "C:/Windows/Fonts/consolab.ttf"
HEADER = (31, 36, 214)
GRID = (191, 197, 207)
BORDER = (218, 222, 226)
PINK = (255, 225, 228)
RED = (200, 16, 46)
INK = (25, 25, 35)
DASH = "\u2014"
COLUMNS = ["nodes", "procs/node", "mean T (s)", "std dev", "S = T1/Tn", "E = S/n", "images/node"]


def split_text(per_node_values):
    """Average images per node over runs, e.g. '51 / 49'."""
    sums, runs = defaultdict(int), 0
    for value in per_node_values:
        if not value:
            continue
        runs += 1
        for part in value.split(","):
            host, count = part.strip().rsplit("=", 1)
            sums[host] += int(count)
    if not runs:
        return DASH
    return " / ".join(f"{sums[h] / runs:.0f}" for h in sorted(sums))


def load(folder):
    folder = Path(folder)
    with open(folder / "benchmark_results.csv", newline="") as f:
        summary = list(csv.DictReader(f))
    per_node = defaultdict(list)
    with open(folder / "benchmark_runs.csv", newline="") as f:
        for r in csv.DictReader(f):
            per_node[(r["processes_per_node"], r["worker_nodes"])].append(r["images_per_node"])
    rows = []
    for r in summary:
        key = (r["processes_per_node"], r["worker_nodes"])
        rows.append([r["worker_nodes"], r["processes_per_node"], f"{float(r['mean_s']):.3f}",
                     f"{float(r['stdev_s']):.3f}", f"{float(r['speedup']):.2f}",
                     f"{float(r['efficiency']):.2f}", split_text(per_node[key])])
    best = min(range(len(summary)), key=lambda i: float(summary[i]["mean_s"]))
    return rows, best


def placeholder():
    rows = []
    for procs in ("1", "2", "4"):
        rows.append(["1", procs, DASH, DASH, "1.00", "1.00", "100"])
        rows.append(["2", procs, DASH, DASH, DASH, DASH, DASH])
    return rows, None


def main():
    rows, best = load(sys.argv[1]) if len(sys.argv) > 1 else placeholder()
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    pad = 10
    d.rectangle([0, 0, W - 1, H - 1], outline=BORDER, width=pad)
    x0, y0, x1, y1 = pad + 4, pad + 4, W - pad - 5, H - pad - 5
    weights = [0.9, 1.25, 1.35, 1.1, 1.3, 1.15, 1.45]
    total = sum(weights)
    col_x = [x0]
    for w in weights:
        col_x.append(col_x[-1] + (x1 - x0) * w / total)
    col_x[-1] = x1
    row_h = (y1 - y0) / (len(rows) + 1)
    size = 38 if len(rows) <= 8 else 30
    font = ImageFont.truetype(MONO, size)
    bold = ImageFont.truetype(MONO_B, size)
    head = ImageFont.truetype(MONO_B, 32)

    d.rectangle([x0, y0, x1, y0 + row_h], fill=HEADER)
    for c, text in enumerate(COLUMNS):
        d.text(((col_x[c] + col_x[c + 1]) / 2, y0 + row_h / 2), text, font=head,
               fill="white", anchor="mm")
    for r, row in enumerate(rows):
        top = y0 + row_h * (r + 1)
        hot = r == best
        if hot:
            d.rectangle([x0, top, x1, top + row_h], fill=PINK)
        for c, text in enumerate(row):
            f = bold if hot else font
            assert d.textlength(text, font=f) < col_x[c + 1] - col_x[c] - 10, text
            d.text(((col_x[c] + col_x[c + 1]) / 2, top + row_h / 2), text,
                   font=f, fill=RED if hot else INK, anchor="mm")
        # thicker line between processes-per-node groups
        new_group = r > 0 and rows[r][1] != rows[r - 1][1]
        d.line([(x0, top), (x1, top)], fill=(120, 126, 140) if new_group else GRID,
               width=5 if new_group else 3)
    for x in col_x[1:-1]:
        d.line([(x, y0 + row_h), (x, y1)], fill=GRID, width=3)
        d.line([(x, y0), (x, y0 + row_h)], fill=(108, 115, 193), width=3)
    d.rectangle([x0, y0, x1, y1], outline=GRID, width=3)

    out = Path(__file__).resolve().parent / "bench_table.png"
    img.save(out)
    print("wrote", out)


if __name__ == "__main__":
    main()
