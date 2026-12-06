#!/usr/bin/env python3
"""把 wiki/lN.txt（每行：站名 累计里程米）合成 wiki_distances.csv。文件名 l1.txt→1号线，lpj.txt→浦江线。"""
import csv, glob, os, re, sys
out = []
for fn in sorted(glob.glob(os.path.join(sys.argv[1] if len(sys.argv) > 1 else "wiki", "l*.txt"))):
    tag = os.path.basename(fn)[1:-4]
    line = "浦江线" if tag == "pj" else f"{re.sub(r'[a-z]$', '', tag)}号线"
    rows = [l.split() for l in open(fn, encoding="utf-8") if l.strip()]
    for (a, x), (b, y) in zip(rows, rows[1:]):
        if "NA" in (x, y):
            continue
        out.append([line, a, b, f"{abs(float(y) - float(x)) / 1000:.3f}"])
with open("wiki_distances.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f); w.writerow(["line", "from", "to", "distance_km"]); w.writerows(out)
print(len(out), "段")
