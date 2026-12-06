#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
从百度地图地铁数据（xiedajian/subway-map 的 city-289.json）整理上海全网 edges.csv。

- 车站、线路走向、换乘关系来自百度数据（2026-10 版）
- 站间距：优先用 wiki_distances.csv 里的维基百科里程（按线路逐段）；
  没有的用车站坐标直线距离 × 弯曲系数（用有维基数据的区段标定）
- 不含磁浮线、金山铁路、市域机场线（不适用地铁票价）

用法：python3 build_network.py raw/city-289.json [--wiki wiki_distances.csv] -o edges.csv
"""
import argparse
import csv
import json
import math
import re
import statistics
import sys
from collections import defaultdict

EXCLUDE = ("磁悬浮", "金山铁路", "市域机场线")
R = 6378137.0

# 站名统一：去掉百度为区分站台加的后缀，合并同一换乘站
RENAME = {
    "浦东南路(原东昌路)": "浦东南路",
    "曹杨路(14)": "曹杨路",                 # 14 号线与 3/4/11 号线虚拟换乘
    "东川路(5号线支线)": "东川路",
    "浦东1号2号航站楼(2号线)": "浦东1号2号航站楼",
}


# 17 号线"国家会展中心"（原诸光路）与 2 号线"国家会展中心"（原徐泾东）不是同一车站，换乘关系未确认
KEEP_SID = {"国家会展中心(17号线)"}


def norm(name):
    name = RENAME.get(name, name)
    return name


def line_name(lb):
    m = re.match(r"(\d+号线|浦江线)", lb)
    return m.group(1) if m else lb


MCBAND = [12890594.86, 8362377.87, 5591021, 3481989.83, 1678043.12, 0]
MC2LL = [
    [1.410526172116255e-8, 0.00000898305509648872, -1.9939833816331, 200.9824383106796, -187.2403703815547,
     91.6087516669843, -23.38765649603339, 2.57121317296198, -0.03801003308653, 17337981.2],
    [-7.435856389565537e-9, 0.000008983055097726239, -0.78625201886289, 96.32687599759846, -1.85204757529826,
     -59.36935905485877, 47.40033549296737, -16.50741931063887, 2.28786674699375, 10260144.86],
    [-3.030883460898826e-8, 0.00000898305509983578, 0.30071316287616, 59.74293618442277, 7.357984074871,
     -25.38371002664745, 13.45380521110908, -3.29883767235584, 0.32710905363475, 6856817.37],
    [-1.981981304930552e-8, 0.000008983055099779535, 0.03278182852591, 40.31678527705744, 0.65659298677277,
     -4.44255534477492, 0.85341911805263, 0.12923347998204, -0.04625736007561, 4482777.06],
    [3.09191371068437e-9, 0.000008983055096812155, 0.00006995724062, 23.10934304144901, -0.00023663490511,
     -0.6321817810242, -0.00663494467273, 0.03430082397953, -0.00466043876332, 2555164.4],
    [2.890871144776878e-9, 0.000008983055095805407, -3.068298e-8, 7.47137025468032, -0.00000353937994,
     -0.02145144861037, -0.00001234426596, 0.00010322952773, -0.00000323890364, 826088.5],
]


def mc_to_ll(x, y):
    """百度墨卡托（BD09MC）→ 百度经纬度（BD09）。"""
    ay = abs(y)
    for band, c in zip(MCBAND, MC2LL):
        if ay >= band:
            break
    lng = c[0] + c[1] * abs(x)
    t = ay / c[9]
    lat = c[2] + c[3] * t + c[4] * t ** 2 + c[5] * t ** 3 + c[6] * t ** 4 + c[7] * t ** 5 + c[8] * t ** 6
    return math.copysign(lat, y), math.copysign(lng, x)


LAT0 = 31.2


def to_xy_m(px, py):
    """百度墨卡托 → 以上海为中心的局部平面坐标（米），上海范围内误差远小于 0.1%。"""
    lat, lng = mc_to_ll(px, py)
    k = math.pi / 180 * R
    return lng * k * math.cos(math.radians(LAT0)), lat * k


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("city_json")
    ap.add_argument("--wiki", help="维基里程 CSV：line,from,to,distance_km")
    ap.add_argument("-o", "--output", default="edges.csv")
    ap.add_argument("--report", default="build_report.txt")
    args = ap.parse_args()

    d = json.load(open(args.city_json, encoding="utf-8"))
    coords = {}
    seqs = []                                         # (线路, [站名...], 是否环线)
    for l in d["subways"]["l"]:
        a = l["l_xmlattr"]
        if any(x in a["lb"] for x in EXCLUDE):
            continue
        ln = line_name(a["lb"])
        st = []
        for p in l["p"]:
            q = p["p_xmlattr"]
            if not q.get("st"):
                continue
            # 一般用显示名（合并换乘站）；KEEP_SID 里的站与同名站并非同一车站，保留百度的区分名
            n = norm(q["sid"] if q["sid"] in KEEP_SID else (q.get("lb") or q["sid"]))
            if st and st[-1] == n:                    # 数据里偶有重复站点
                continue
            st.append(n)
            if "px" in q:
                coords.setdefault(n, []).append(to_xy_m(q["px"], q["py"]))
        seqs.append((ln, st, bool(a.get("loop"))))

    # 同名车站的坐标取平均；记录相距较远的同名站（可能其实不是同一站）
    report = []
    pos = {}
    for n, xs in coords.items():
        cx = statistics.mean(x for x, _ in xs)
        cy = statistics.mean(y for _, y in xs)
        spread = max(math.dist((cx, cy), p) for p in xs)
        if spread > 400:
            report.append(f"同名站坐标相距较远：{n} 最大偏差 {spread:.0f} m")
        pos[n] = (cx, cy)

    # 相邻站对（按线路去重）
    pairs = {}
    for ln, st, loop in seqs:
        seq = st + ([st[0]] if loop else [])
        for a, b in zip(seq, seq[1:]):
            key = (ln, frozenset((a, b)))
            if key not in pairs:
                pairs[key] = (a, b)

    wiki = {}
    if args.wiki:
        with open(args.wiki, encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                wiki[(r["line"], frozenset((norm(r["from"]), norm(r["to"]))))] = float(r["distance_km"])

    # 用有维基里程的区段标定弯曲系数
    ratios = []
    for key, (a, b) in pairs.items():
        if key in wiki and a in pos and b in pos:
            chord = math.dist(pos[a], pos[b]) / 1000
            if chord > 0.3:
                ratios.append(wiki[key] / chord)
    factor = statistics.median(ratios) if ratios else 1.06
    report.append(f"弯曲系数（维基里程 / 坐标直线距离）中位数 {factor:.4f}，样本 {len(ratios)} 段"
                  + (f"，四分位 {statistics.quantiles(ratios, n=4)}" if len(ratios) > 4 else ""))

    wiki_any = {fs: v for (_, fs), v in wiki.items()}      # 共线区段：别的线有维基里程也可用
    rows, n_wiki = [], 0
    per_line = defaultdict(lambda: [0, 0])
    for (ln, _), (a, b) in pairs.items():
        key = (ln, frozenset((a, b)))
        if key in wiki or key[1] in wiki_any:
            dist, src = wiki.get(key, wiki_any.get(key[1])), "wiki"
            n_wiki += 1
            per_line[ln][0] += 1
        elif a in pos and b in pos:
            dist, src = math.dist(pos[a], pos[b]) / 1000 * factor, "coord"
        else:
            sys.exit(f"{ln} {a}–{b} 既无维基里程也无坐标，请在 wiki/ 里补充")
            per_line[ln][1] += 1
        rows.append([ln, a, b, f"{dist:.3f}", src])

    unused = [k for k in wiki if k not in pairs]
    for ln, fs in unused:
        report.append(f"维基里程未匹配到百度区段：{ln} {'–'.join(sorted(fs))}")

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["line", "from", "to", "distance_km", "source"])
        w.writerows(sorted(rows, key=lambda r: (int(re.sub(r"\D", "", r[0]) or 99), r[0])))

    stations = {n for _, st, _ in seqs for n in st}
    report.insert(0, f"线路 {len(set(l for l, _, _ in seqs))} 条，车站 {len(stations)} 个，区段 {len(rows)} 段，"
                     f"其中维基里程 {n_wiki} 段，坐标估算 {len(rows) - n_wiki} 段")
    for ln in sorted(per_line, key=lambda s: int(re.sub(r"\D", "", s) or 99)):
        w_, c_ = per_line[ln]
        report.append(f"  {ln}: 维基 {w_} 段，坐标估算 {c_} 段")
    open(args.report, "w", encoding="utf-8").write("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    main()
