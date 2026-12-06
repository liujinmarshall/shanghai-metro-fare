#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
查询两站之间的新、旧票价（读取 fit_distances.py 输出的 predicted_fares.csv）。

用法：
  python3 query_fare.py 莘庄 人民广场
  python3 query_fare.py 莘庄            # 列出从该站到全网所有站
  python3 query_fare.py               # 交互模式，逐行输入"起点 终点"
  --file 指定结果文件，默认 out/predicted_fares.csv
"""
import argparse
import csv
import signal
import sys

if hasattr(signal, "SIGPIPE"):
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)   # 允许 | head 截断输出


def load(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    idx = {}
    for r in rows:
        idx[(r["起点"], r["终点"])] = r
        idx[(r["终点"], r["起点"])] = r
    stations = sorted({r["起点"] for r in rows} | {r["终点"] for r in rows})
    return idx, stations


def fmt(r, a, b):
    def part(name, fare, rng, known):
        s = f"{name} {fare} 元"
        if known:
            s += f"（官方 {known} 元）"
        elif rng != str(fare):
            s += f"（可能 {rng} 元）"
        return s
    return (f"{a} → {b}  {r['反推里程']} km  |  "
            + part("新", r["新票价"], r["新票价范围"], r["已知新票价"]) + "  |  "
            + part("旧", r["旧票价"], r["旧票价范围"], r["已知旧票价"])
            + f"  |  差额 {r['新旧差额']}")


def find(name, stations):
    if name in stations:
        return name
    hits = [s for s in stations if name in s]
    if len(hits) == 1:
        return hits[0]
    print(f"  找不到车站 '{name}'" + (f"，是否指：{'、'.join(hits[:10])}" if hits else ""))
    return None


def query(idx, stations, a, b=None):
    a = find(a, stations)
    if not a:
        return
    if b is None:
        rows = [(idx[(a, s)], s) for s in stations if s != a]
        rows.sort(key=lambda t: float(t[0]["反推里程"]))
        for r, s in rows:
            print(fmt(r, a, s))
        return
    b = find(b, stations)
    if not b:
        return
    if a == b:
        print("  起终点相同")
        return
    print(fmt(idx[(a, b)], a, b))


def main():
    ap = argparse.ArgumentParser(description="查询上海地铁两站间新、旧票价")
    ap.add_argument("stations", nargs="*")
    ap.add_argument("--file", default="out/predicted_fares.csv")
    args = ap.parse_args()
    idx, stations = load(args.file)
    if args.stations:
        query(idx, stations, *args.stations[:2])
        return
    print("输入：起点 终点（只输入一个站名则列出到全网所有站），空行退出")
    for line in sys.stdin:
        parts = line.split()
        if not parts:
            break
        query(idx, stations, *parts[:2])


if __name__ == "__main__":
    main()
