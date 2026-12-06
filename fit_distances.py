#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
上海地铁计费里程反推

用一批官方票价，把站间距初值（维基、环评等）修正为与所有票价一致的计费里程，
并输出：每段里程的可行范围、与数据冲突的票价、全网站对票价预测、最值得补查的站对。

用法见 README.md。依赖：numpy、scipy。
"""
import argparse
import bisect
import csv
import os
import sys
from collections import defaultdict

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

BASE_FARE = 3
EPS = 0.005      # 严格不等式用的小量（km）
ZERO_W = 1e-9    # csgraph 把 0 权重当作无边，用极小值代替


# ---------------------------------------------------------------- 票价规则

def make_breaks(first, step, upto=400.0):
    b = list(first)
    while b[-1] < upto:
        b.append(b[-1] + step)
    return b


SCHEMES = {
    # 2026-12-01 起：0–4 km 3 元；之后每 4,4,4,7,7,10,10 km 加 1 元；50 km 以上每 15 km 加 1 元
    "new": make_breaks([4, 8, 12, 16, 23, 30, 40, 50], 15),
    # 2005-09 至 2026-11：0–6 km 3 元；之后每 10 km 加 1 元
    "old": make_breaks([6], 10),
}


class FareRule:
    """boundary='upper'：恰好落在档位边界上的里程算低档（0–4 km 含 4 km 为 3 元）。
    boundary='lower'：恰好落在边界上算高档。"""

    def __init__(self, boundary="upper"):
        assert boundary in ("upper", "lower")
        self.boundary = boundary
        self.side = "left" if boundary == "upper" else "right"

    def fare(self, d, scheme):
        B = SCHEMES[scheme]
        k = bisect.bisect_left(B, d) if self.side == "left" else bisect.bisect_right(B, d)
        return BASE_FARE + k

    def fare_arr(self, d, scheme):
        return BASE_FARE + np.searchsorted(SCHEMES[scheme], d, side=self.side)

    def band(self, fare, scheme):
        """票价对应的里程区间 [lo, hi]，开闭已折算进 EPS。"""
        B = SCHEMES[scheme]
        k = fare - BASE_FARE
        if k < 0 or k >= len(B):
            raise ValueError(f"票价 {fare} 元超出 {scheme} 规则范围")
        lo = B[k - 1] if k > 0 else 0.0
        hi = B[k]
        if self.boundary == "upper":      # lo < d <= hi
            return (lo + EPS if k > 0 else 0.0), hi
        return lo, hi - EPS               # lo <= d < hi

    def margin(self, d, scheme):
        """里程离最近档位边界的距离。"""
        B = np.asarray(SCHEMES[scheme])
        idx = np.searchsorted(B, d)
        up = np.abs(B[np.minimum(idx, len(B) - 1)] - d)
        down = np.where(idx > 0, np.abs(d - B[np.maximum(idx - 1, 0)]), np.inf)
        return np.minimum(up, down)


# ---------------------------------------------------------------- 线网

def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{k.strip(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


class Network:
    def __init__(self, edges_path, transfers_path=None, split_path=None, quiet=False):
        split = set()
        if split_path:
            with open(split_path, encoding="utf-8-sig") as f:
                split = {ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")}
        self.node_index, self.node_names = {}, []
        self.station_nodes = defaultdict(list)
        self.stations = []

        def node(station, line):
            name = f"{station}@{line}" if station in split else station
            if name not in self.node_index:
                self.node_index[name] = len(self.node_names)
                self.node_names.append(name)
                if station not in self.station_nodes:
                    self.stations.append(station)
                self.station_nodes[station].append(self.node_index[name])
            return self.node_index[name]

        var_index, init_vals = {}, []
        self.var_nodes, self.var_lines = [], []
        for r in read_csv(edges_path):
            line = r["line"]
            u, v = node(r["from"], line), node(r["to"], line)
            key = (min(u, v), max(u, v))
            if key not in var_index:
                var_index[key] = len(self.var_nodes)
                self.var_nodes.append(key)
                self.var_lines.append(set())
                init_vals.append([])
            i = var_index[key]
            self.var_lines[i].add(line)
            init_vals[i].append(float(r["distance_km"]))
        self.x0 = np.array([np.mean(v) for v in init_vals])
        for i, v in enumerate(init_vals):
            if max(v) - min(v) > 0.05 and not quiet:
                print(f"  注意：{self.edge_label(i)} 在不同线路下初值不一致 {v}，取平均", file=sys.stderr)

        self.fixed = []
        if transfers_path:
            for r in read_csv(transfers_path):
                a, b = r["from"], r["to"]
                for nm in (a, b):
                    if nm not in self.node_index:
                        sys.exit(f"transfers 文件里的节点 '{nm}' 不存在（拆分站请写成 站名@线路）")
                self.fixed.append((self.node_index[a], self.node_index[b], float(r["distance_km"])))
        self.n, self.E = len(self.node_names), len(self.var_nodes)

    def edge_label(self, i):
        u, v = self.var_nodes[i]
        return f"{self.node_names[u]}–{self.node_names[v]}"

    def shortest(self, x, only=None):
        """only：只用这些变量边（布尔数组），且不使用 transfers 里的固定连接。"""
        best = {}

        def put(u, v, wt, ref):
            for a, b in ((u, v), (v, u)):
                if (a, b) not in best or wt < best[(a, b)][0]:
                    best[(a, b)] = (wt, ref)

        for i, (u, v) in enumerate(self.var_nodes):
            if only is None or only[i]:
                put(u, v, float(x[i]), ("v", i))
        if only is None:
            for u, v, d in self.fixed:
                put(u, v, d, ("f", d))
        keys = list(best)
        g = csr_matrix(([max(best[k][0], ZERO_W) for k in keys],
                        ([k[0] for k in keys], [k[1] for k in keys])), shape=(self.n, self.n))
        D, P = dijkstra(g, directed=True, return_predecessors=True)
        return D, P, best

    def path(self, i, j, P, best):
        """节点 i→j 的最短路径，返回 (变量边编号元组, 固定里程)。"""
        vs, const = [], 0.0
        while j != i:
            p = P[i, j]
            if p < 0:
                return None
            ref = best[(p, j)][1]
            if ref[0] == "v":
                vs.append(ref[1])
            else:
                const += ref[1]
            j = p
        return tuple(sorted(vs)), round(const, 6)

    def od_nodes(self, D, a, b):
        best = None
        for i in self.station_nodes[a]:
            for j in self.station_nodes[b]:
                if best is None or D[i, j] < D[best]:
                    best = (i, j)
        return best

    def station_matrix(self, D):
        R = np.vstack([D[self.station_nodes[s]].min(0) for s in self.stations])
        return np.column_stack([R[:, self.station_nodes[s]].min(1) for s in self.stations])


# ---------------------------------------------------------------- 观测

class Obs:
    __slots__ = ("a", "b", "fare", "scheme", "row")

    def __init__(self, a, b, fare, scheme, row):
        self.a, self.b, self.fare, self.scheme, self.row = a, b, fare, scheme, row


def load_obs(path, net):
    obs, bad = [], 0
    for n, r in enumerate(read_csv(path), start=2):
        a, b = r["origin"], r["destination"]
        scheme = r.get("scheme") or "new"
        if scheme not in SCHEMES:
            sys.exit(f"fares 第 {n} 行：scheme 只能是 new 或 old")
        if a not in net.station_nodes or b not in net.station_nodes:
            print(f"  跳过 fares 第 {n} 行：站名不在线网里（{a} / {b}）", file=sys.stderr)
            bad += 1
            continue
        if a == b:
            continue
        obs.append(Obs(a, b, int(float(r["fare"])), scheme, n))
    return obs, bad


def effective_fare(o, pth, net, line5):
    """旧规则下仅乘 5 号线有 1 元优惠：观测票价 +1 才是路网票价。"""
    if o.scheme == "old" and line5 and pth[0] and all(net.var_lines[e] <= {line5} for e in pth[0]):
        return o.fare + 1
    return o.fare


# ---------------------------------------------------------------- 线性规划

def build_constraints(net, bands, upper, lower):
    """变量顺序：x(E) | u(E) | s(K)。返回 A_ub, b_ub。"""
    E, K = net.E, len(bands)
    rows, cols, vals, b = [], [], [], []
    r = 0
    for e in range(E):                       # u >= |x - x0|
        rows += [r, r, r + 1, r + 1]
        cols += [e, E + e, e, E + e]
        vals += [1, -1, -1, -1]
        b += [net.x0[e], -net.x0[e]]
        r += 2
    for k in range(K):
        lo, hi = bands[k]
        vs, c = upper[k]                     # 当前最短路径 <= hi + s
        rows += [r] * (len(vs) + 1)
        cols += list(vs) + [2 * E + k]
        vals += [1] * len(vs) + [-1]
        b.append(hi - c)
        r += 1
        if lo > 0:
            for vs, c in lower[k]:           # 见过的所有路径 >= lo - s
                rows += [r] * (len(vs) + 1)
                cols += list(vs) + [2 * E + k]
                vals += [-1] * len(vs) + [-1]
                b.append(c - lo)
                r += 1
    A = csr_matrix((vals, (rows, cols)), shape=(r, 2 * E + K))
    return A, np.array(b)


def solve(c, A, b, bounds):
    res = linprog(c, A_ub=A, b_ub=b, bounds=bounds, method="highs")
    if res.status != 0:
        raise RuntimeError(f"线性规划求解失败：{res.message}")
    return res


def fit(net, obs, rule, args):
    E, K = net.E, len(obs)
    dev = np.maximum(net.x0 * args.max_dev, args.max_abs_dev)
    lb = np.maximum(net.x0 - dev, 0.05)
    ub = net.x0 + dev
    x_bounds = list(zip(lb, ub))
    bounds = x_bounds + [(0, None)] * E + [(0, None)] * K
    cost = np.r_[np.zeros(E), np.ones(E), np.full(K, args.penalty)]

    x, s = net.x0.copy(), np.zeros(K)
    lower = [set() for _ in obs]
    for it in range(1, args.max_iter + 1):
        D, P, best = net.shortest(x)
        bands, upper, new = [], [], 0
        for k, o in enumerate(obs):
            i, j = net.od_nodes(D, o.a, o.b)
            pth = net.path(i, j, P, best)
            if pth is None:
                sys.exit(f"{o.a} 与 {o.b} 之间不连通，请检查 edges 文件")
            bands.append(rule.band(effective_fare(o, pth, net, args.line5), o.scheme))
            upper.append(pth)
            if pth not in lower[k]:
                lower[k].add(pth)
                new += 1
        if it > 1 and new == 0:
            break
        A, b = build_constraints(net, bands, upper, lower)
        res = solve(cost, A, b, bounds)
        x, s = res.x[:E], res.x[2 * E:]
    else:
        print(f"  注意：迭代 {args.max_iter} 次未完全收敛，结果仍可用但建议加大 --max-iter", file=sys.stderr)
    return dict(x=x, s=s, bands=bands, upper=upper, lower=lower,
                x_bounds=x_bounds, iters=it, D=D)


def feas_constraints(net, bands, upper, lower, slack):
    """只含 x 的可行域：所有票价约束（允许误差固定为拟合时的 slack）。"""
    rows, cols, vals, b = [], [], [], []
    r = 0
    for k, (lo, hi) in enumerate(bands):
        vs, c = upper[k]
        rows += [r] * len(vs); cols += list(vs); vals += [1] * len(vs)
        b.append(hi - c + slack[k] + 1e-7); r += 1
        if lo > 0:
            for vs, c in lower[k]:
                rows += [r] * len(vs); cols += list(vs); vals += [-1] * len(vs)
                b.append(c - lo + slack[k] + 1e-7); r += 1
    return csr_matrix((vals, (rows, cols)), shape=(r, net.E)), np.array(b)


def new_violations(net, obs, rule, state, x, args):
    """x 下出现的、尚未加入约束且里程低于票价下限的新路径；返回加入的条数。"""
    D, P, best = net.shortest(x)
    added = 0
    for k, o in enumerate(obs):
        i, j = net.od_nodes(D, o.a, o.b)
        lo, hi = state["bands"][k]
        if lo > 0 and D[i, j] < lo - state["s"][k] - 1e-4:
            pth = net.path(i, j, P, best)
            if pth not in state["lower"][k]:
                state["lower"][k].add(pth)
                added += 1
    return added


def extreme_solve(net, obs, rule, state, c, args, max_rounds=15):
    """沿方向 c 求极端可行解；若出现新的更短路径就加入约束再求（割平面）。"""
    for _ in range(max_rounds):
        A, b = feas_constraints(net, state["bands"], state["upper"], state["lower"], state["s"])
        x = solve(c, A, b, state["x_bounds"]).x
        if new_violations(net, obs, rule, state, x, args) == 0:
            return x
    return None


def explore(net, obs, rule, state, args):
    """返回每段里程的可行范围，以及一批与全部票价一致的可行解样本。"""
    E = net.E
    rng = np.random.default_rng(0)
    samples = []
    for n in range(args.random_samples):          # 随机方向：顺带把缺失的路径约束补全
        x = extreme_solve(net, obs, rule, state, rng.normal(size=E), args)
        if x is not None:
            samples.append(x)
    covered = sorted(set(e for vs, _ in state["upper"] for e in vs))
    xmin = np.array([lo for lo, _ in state["x_bounds"]])
    xmax = np.array([hi for _, hi in state["x_bounds"]])
    if not args.no_ranges:
        for n, e in enumerate(covered, 1):
            for sign in (1, -1):
                c = np.zeros(E); c[e] = sign
                x = extreme_solve(net, obs, rule, state, c, args)
                if x is None:
                    continue
                if sign > 0:
                    xmin[e] = x[e]
                else:
                    xmax[e] = x[e]
                if rng.random() < args.range_sample_rate:
                    samples.append(x)
            if n % 50 == 0:
                print(f"  里程范围：{n}/{len(covered)}", file=sys.stderr)
    return xmin, xmax, samples


# ---------------------------------------------------------------- 输出

def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser(description="用官方票价反推上海地铁站间计费里程")
    ap.add_argument("--edges", required=True, help="站间距初值 CSV：line,from,to,distance_km")
    ap.add_argument("--fares", required=True, help="官方票价 CSV：origin,destination,fare[,scheme]")
    ap.add_argument("--transfers", help="额外连接 CSV：from,to,distance_km（距离固定，不参与反推）")
    ap.add_argument("--split", help="不按同名合并的车站列表（每行一个站名）")
    ap.add_argument("--out", default="out", help="输出目录")
    ap.add_argument("--boundary", choices=["upper", "lower"], default="upper",
                    help="恰在档位边界的里程算低档(upper，默认)还是高档(lower)")
    ap.add_argument("--max-dev", type=float, default=0.3, help="每段里程允许偏离初值的比例，默认 0.3")
    ap.add_argument("--max-abs-dev", type=float, default=0.5,
                    help="每段里程允许偏离初值的最小绝对量（km），默认 0.5；与比例取较大者")
    ap.add_argument("--penalty", type=float, default=100.0, help="违反票价约束的惩罚权重")
    ap.add_argument("--max-iter", type=int, default=100)
    ap.add_argument("--line5", default="5号线", help="旧规则 5 号线内部优惠所指线路名，留空则不处理")
    ap.add_argument("--suggest", type=int, default=40, help="建议补查的站对数量")
    ap.add_argument("--random-samples", type=int, default=150, help="随机方向可行解数量（用于票价不确定性）")
    ap.add_argument("--range-sample-rate", type=float, default=0.2,
                    help="求每段里程范围时得到的极端解，按此比例也加入样本")
    ap.add_argument("--max-drop-rounds", type=int, default=10, help="自动剔除冲突票价的最多轮数")
    ap.add_argument("--keep-conflicts", action="store_true", help="不自动剔除冲突票价，只报告")
    ap.add_argument("--no-ranges", action="store_true", help="不逐段求里程范围（快很多；票价不确定性仍用随机样本估计）")
    ap.add_argument("--truth", help="（仅测试用）真实里程 CSV，用于评估反推精度")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    rule = FareRule(args.boundary)
    net = Network(args.edges, args.transfers, args.split)
    obs, bad = load_obs(args.fares, net)
    print(f"线网：{len(net.stations)} 个车站，{net.E} 段站间距；票价观测 {len(obs)} 条"
          + (f"（跳过 {bad} 条）" if bad else ""))
    if not obs:
        sys.exit("没有可用的票价观测")

    # 先整体拟合；有冲突的票价剔除后重拟合，避免一条错数据把周围里程带偏
    conflicts = []
    for rnd in range(args.max_drop_rounds + 1):
        state = fit(net, obs, rule, args)
        x, s = state["x"], state["s"]
        bad = [k for k in range(len(obs)) if s[k] > 1e-4]
        if not bad or rnd == args.max_drop_rounds or args.keep_conflicts:
            break
        D, P, best = net.shortest(x)
        worst = max(s[k] for k in bad)
        drop = {k for k in bad if s[k] >= 0.5 * worst}   # 每轮只剔最严重的一批
        for k in sorted(drop):
            o = obs[k]
            i, j = net.od_nodes(D, o.a, o.b)
            lo, hi = state["bands"][k]
            conflicts.append([o.row, o.a, o.b, o.scheme, o.fare, f"{D[i, j]:.3f}",
                              f"{lo:.3f}–{hi:.3f}", f"{s[k]:.3f}", "已剔除"])
        obs = [o for k, o in enumerate(obs) if k not in drop]
    print(f"反推完成（使用 {len(obs)} 条票价，剔除 {len(conflicts)} 条冲突）")
    D, P, best = net.shortest(x)
    for k, o in enumerate(obs):
        if s[k] > 1e-4:
            i, j = net.od_nodes(D, o.a, o.b)
            lo, hi = state["bands"][k]
            conflicts.append([o.row, o.a, o.b, o.scheme, o.fare, f"{D[i, j]:.3f}",
                              f"{lo:.3f}–{hi:.3f}", f"{s[k]:.3f}", "保留(未满足)"])
    write_csv(os.path.join(args.out, "conflicts.csv"),
              ["fares行号", "起点", "终点", "规则", "票价", "反推里程", "该票价应在区间", "差距km", "处理"],
              sorted(conflicts, key=lambda r: -float(r[-2])))

    # 范围
    print("探索可行域（里程范围与票价不确定性）…")
    xmin, xmax, samples = explore(net, obs, rule, state, args)
    print(f"  可行解样本 {len(samples)} 个")

    n_obs = np.zeros(net.E, int)
    for vs, _ in state["upper"]:
        for e in vs:
            n_obs[e] += 1
    rows = []
    for e in range(net.E):
        u, v = net.var_nodes[e]
        note = "无票价覆盖，保持初值" if n_obs[e] == 0 else (
            "已确定" if xmax[e] - xmin[e] < 0.02 else "")
        rows.append(["/".join(sorted(net.var_lines[e])), net.node_names[u], net.node_names[v],
                     f"{net.x0[e]:.3f}", f"{x[e]:.3f}", f"{x[e] - net.x0[e]:+.3f}",
                     f"{xmin[e]:.3f}", f"{xmax[e]:.3f}", n_obs[e], note])
    write_csv(os.path.join(args.out, "fitted_edges.csv"),
              ["线路", "起站", "终站", "初值", "反推值", "修正量", "范围下限", "范围上限",
               "覆盖票价数", "备注"], rows)

    # 全网预测：新票价 + 旧票价（旧规则含 5 号线内部优惠）
    S = net.stations
    only5 = None
    if args.line5:
        only5 = np.array([lines <= {args.line5} for lines in net.var_lines])
        if not only5.any():
            only5 = None

    def fares_for(v):
        D = net.station_matrix(net.shortest(v)[0])
        Fo = rule.fare_arr(D, "old")
        if only5 is not None:      # 最短路径只走 5 号线（5 号线内部里程等于全网最短里程）
            D5 = net.station_matrix(net.shortest(v, only=only5)[0])
            Fo = Fo - (np.isfinite(D5) & (D5 <= D + 1e-6))
        return D, rule.fare_arr(D, "new"), Fo

    Dfit, Ffit, Ofit = fares_for(x)
    Dmin, Dmax = Dfit.copy(), Dfit.copy()
    Fmin, Fmax, Omin, Omax = Ffit.copy(), Ffit.copy(), Ofit.copy(), Ofit.copy()
    for v in samples:      # 票价范围 = 所有可行解样本下票价的最小、最大值
        Dv, Fv, Ov = fares_for(v)
        Dmin, Dmax = np.minimum(Dmin, Dv), np.maximum(Dmax, Dv)
        Fmin, Fmax = np.minimum(Fmin, Fv), np.maximum(Fmax, Fv)
        Omin, Omax = np.minimum(Omin, Ov), np.maximum(Omax, Ov)
    observed = {"new": {}, "old": {}}
    for o in obs:
        observed[o.scheme][frozenset((o.a, o.b))] = o.fare
    iu = np.triu_indices(len(S), 1)
    pred_rows, cands = [], []
    margin = rule.margin(Dfit[iu], "new")

    def rng_txt(lo, hi):
        return f"{lo}" if lo == hi else f"{lo}–{hi}"

    for n, (a, b) in enumerate(zip(*iu)):
        key = frozenset((S[a], S[b]))
        of, oo = observed["new"].get(key, ""), observed["old"].get(key, "")
        pred_rows.append([S[a], S[b], f"{Dfit[a, b]:.3f}", f"{Dmin[a, b]:.3f}", f"{Dmax[a, b]:.3f}",
                          Ffit[a, b], rng_txt(Fmin[a, b], Fmax[a, b]), of,
                          Ofit[a, b], rng_txt(Omin[a, b], Omax[a, b]), oo,
                          f"{Ffit[a, b] - Ofit[a, b]:+d}"])
        if Fmin[a, b] != Fmax[a, b] and of == "":
            cands.append((margin[n], a, b))
    write_csv(os.path.join(args.out, "predicted_fares.csv"),
              ["起点", "终点", "反推里程", "样本里程最小", "样本里程最大",
               "新票价", "新票价范围", "已知新票价",
               "旧票价", "旧票价范围", "已知旧票价", "新旧差额"], pred_rows)
    unsure = len(cands)

    # 补查建议：在票价不确定的站对里，贪心挑能覆盖最多"宽范围"里程段的
    cands.sort()
    cands = cands[:5000]
    Dn, P, best = net.shortest(x)
    width = np.maximum(xmax - xmin, 0) + 1e-3
    cand_paths = []
    for m, a, b in cands:
        i, j = net.od_nodes(Dn, S[a], S[b])
        cand_paths.append((m, a, b, net.path(i, j, P, best)[0]))
    picked, covered = [], set()
    for _ in range(min(args.suggest, len(cand_paths))):
        scores = [sum(width[e] for e in p if e not in covered) - 0.01 * m for m, a, b, p in cand_paths]
        k = int(np.argmax(scores))
        m, a, b, p = cand_paths.pop(k)
        covered.update(p)
        picked.append([S[a], S[b], f"{Dfit[a, b]:.3f}", f"{Fmin[a, b]}–{Fmax[a, b]}", f"{m:.3f}"])
    write_csv(os.path.join(args.out, "to_query.csv"),
              ["起点", "终点", "反推里程", "可能票价", "离档位边界km"], picked)

    print(f"\n结果（{args.out}/）：")
    print(f"  fitted_edges.csv     反推的站间计费里程及范围")
    print(f"  conflicts.csv        与其他数据冲突的票价 {len(conflicts)} 条")
    print(f"  predicted_fares.csv  全网 {len(pred_rows)} 个站对的新、旧票价，新票价不确定 {unsure} 对，"
          f"旧票价不确定 {int(np.sum(Omin[iu] != Omax[iu]))} 对")
    print(f"  to_query.csv         建议补查的 {len(picked)} 个站对")

    if args.truth:
        tnet = Network(args.truth, args.transfers, args.split, quiet=True)
        tmap = {tnet.var_nodes[i]: tnet.x0[i] for i in range(tnet.E)}
        tx = np.array([tmap[k] for k in net.var_nodes])
        err0, err1 = np.abs(net.x0 - tx), np.abs(x - tx)
        Dt = net.station_matrix(net.shortest(tx)[0])
        Ft = rule.fare_arr(Dt, "new")[iu]
        F0 = rule.fare_arr(net.station_matrix(net.shortest(net.x0)[0]), "new")[iu]
        inside = np.mean((tx >= xmin - 1e-6) & (tx <= xmax + 1e-6))
        print("\n与真值对比：")
        print(f"  站间距平均误差：初值 {err0.mean():.3f} km → 反推 {err1.mean():.3f} km"
              f"（最大 {err0.max():.3f} → {err1.max():.3f}）")
        print(f"  真值落在反推范围内的比例：{inside:.1%}")
        print(f"  全网新票价正确率：初值 {np.mean(F0 == Ft):.2%} → 反推 {np.mean(Ffit[iu] == Ft):.2%}")
        To = rule.fare_arr(Dt, "old")
        if only5 is not None:
            D5t = net.station_matrix(net.shortest(tx, only=only5)[0])
            To = To - (np.isfinite(D5t) & (D5t <= Dt + 1e-6))
        To = To[iu]
        print(f"  全网旧票价正确率：反推 {np.mean(Ofit[iu] == To):.2%}；"
              f"真实旧票价落在范围内 {np.mean((To >= Omin[iu]) & (To <= Omax[iu])):.2%}")
        sure = Fmin[iu] == Fmax[iu]
        print(f"  标为确定的站对 {sure.mean():.1%}，其中正确率 {np.mean(Ffit[iu][sure] == Ft[sure]):.2%}；"
              f"真实票价落在[下限,上限]内 {np.mean((Ft >= Fmin[iu]) & (Ft <= Fmax[iu])):.2%}")


if __name__ == "__main__":
    main()
