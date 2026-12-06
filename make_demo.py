#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成一个已知真值的模拟线网，用来检验 fit_distances.py 的反推效果。

输出到 demo/：
  edges_truth.csv  真实计费里程
  edges.csv        带误差的初值（模拟维基数据）
  fares.csv        按真实里程算出的新、旧票价（旧票价含 5 号线内部优惠）
"""
import csv
import os
import random

from fit_distances import FareRule, Network

import sys
random.seed(7)
NNEW, NOLD = (int(a) for a in sys.argv[1:3]) if len(sys.argv) > 2 else (220, 180)
os.makedirs("demo", exist_ok=True)

lines = {
    "1号线": [f"一线{i:02d}" for i in range(18)],
    "2号线": [f"二线{i:02d}" for i in range(18)],
    "3号线": [f"三线{i:02d}" for i in range(16)],
    "5号线": [f"五线{i:02d}" for i in range(8)],
}
# 换乘站：同名即换乘，形成一个三角环，有多条可选路径
for ln, idx, name in [("1号线", 5, "甲站"), ("2号线", 4, "甲站"),
                      ("1号线", 12, "乙站"), ("3号线", 3, "乙站"),
                      ("2号线", 13, "丙站"), ("3号线", 11, "丙站"),
                      ("5号线", 0, "一线00")]:
    lines[ln][idx] = name

truth, init = [], []
for ln, sts in lines.items():
    for a, b in zip(sts, sts[1:]):
        d = round(random.uniform(0.8, 3.2), 3)
        e = random.gauss(0, 0.04) + (random.choice([-0.3, 0.3]) if random.random() < 0.05 else 0)
        truth.append([ln, a, b, d])
        init.append([ln, a, b, round(d + e, 2)])

for name, rows in (("edges_truth.csv", truth), ("edges.csv", init)):
    with open(f"demo/{name}", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["line", "from", "to", "distance_km"])
        w.writerows(rows)

net = Network("demo/edges_truth.csv")
D, P, best = net.shortest(net.x0)
rule = FareRule("upper")
S = net.stations
pairs = [(a, b) for i, a in enumerate(S) for b in S[i + 1:]]

out = []
for scheme, n in (("new", NNEW), ("old", NOLD)):
    for a, b in random.sample(pairs, n):
        i, j = net.od_nodes(D, a, b)
        fare = rule.fare(D[i, j], scheme)
        if scheme == "old":
            vs, _ = net.path(i, j, P, best)
            if all(net.var_lines[e] <= {"5号线"} for e in vs):
                fare -= 1
        out.append([a, b, fare, scheme])

with open("demo/fares.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["origin", "destination", "fare", "scheme"])
    w.writerows(out)

print(f"模拟线网：{len(S)} 站，{len(truth)} 段；票价 {len(out)} 条 → demo/")
