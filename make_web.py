#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成本地票价查询网页（单个 HTML 文件，双击即可在浏览器打开，无需联网和服务器）。

用法：
  python3 make_web.py                                   # 默认读 out/ 下的结果
  python3 make_web.py --edges out/fitted_edges.csv --predicted out/predicted_fares.csv -o 票价查询.html
  python3 make_web.py --edges edges.csv                 # 还没反推时，直接用站间距初值

网页在浏览器里自己算最短路径，显示乘车路线、里程、新旧票价；
如果提供了 predicted_fares.csv，还会显示票价的不确定范围和已知官方票价。
"""
import argparse
import csv
import json
import os
import sys
from datetime import date


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{k.strip(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


def load_edges(path):
    """返回 (区段列表, 是否为反推结果)。"""
    rows = read_csv(path)
    edges = []
    for r in rows:
        if "反推值" in r:                     # fit_distances.py 输出的 fitted_edges.csv
            lines = r["线路"].split("/")
            a, b, d = r["起站"], r["终站"], float(r["反推值"])
        else:                                 # 原始 edges.csv
            lines = [r["line"]]
            a, b, d = r["from"], r["to"], float(r["distance_km"])
        edges.append((a, b, d, lines))
    return edges, bool(rows) and "反推值" in rows[0]


def main():
    ap = argparse.ArgumentParser(description="生成本地票价查询网页")
    ap.add_argument("--edges", default="out/fitted_edges.csv",
                    help="fitted_edges.csv（推荐）或原始 edges.csv")
    ap.add_argument("--predicted", default="out/predicted_fares.csv",
                    help="predicted_fares.csv，可选；提供后显示票价范围和官方票价")
    ap.add_argument("--transfers", help="额外连接 CSV：from,to,distance_km（与 fit_distances.py 相同）")
    ap.add_argument("--line5", default="5号线", help="旧规则 5 号线内部优惠所指线路名，留空则不处理")
    ap.add_argument("--title", default="上海地铁票价查询")
    ap.add_argument("-o", "--output", default="票价查询.html")
    ap.add_argument("--repo", default="", help="源码仓库网址，显示在页脚")
    ap.add_argument("--source-label", help="页面顶部对里程数据的说明，默认按输入自动生成")
    args = ap.parse_args()

    if not os.path.exists(args.edges):
        sys.exit(f"找不到 {args.edges}。先运行 fit_distances.py，或用 --edges 指定原始 edges.csv")
    edges, fitted = load_edges(args.edges)

    # 节点：拆分站写作 站名@线路，显示时用站名
    nodes, nidx = [], {}

    def node(n):
        if n not in nidx:
            nidx[n] = len(nodes)
            nodes.append(n)
        return nidx[n]

    line_names, lidx = [], {}

    def line(l):
        if l not in lidx:
            lidx[l] = len(line_names)
            line_names.append(l)
        return lidx[l]

    E = [[node(a), node(b), round(d, 3), [line(l) for l in ls]] for a, b, d, ls in edges]
    if args.transfers:
        for r in read_csv(args.transfers):
            E.append([node(r["from"]), node(r["to"]), round(float(r["distance_km"]), 3), []])

    station_of = [n.split("@")[0] for n in nodes]
    stations = sorted(set(station_of))
    sidx = {s: i for i, s in enumerate(stations)}

    extra = {}
    has_pred = bool(args.predicted) and os.path.exists(args.predicted)
    if has_pred:
        for r in read_csv(args.predicted):
            if r["起点"] not in sidx or r["终点"] not in sidx:
                continue
            nr, orr = r.get("新票价范围", ""), r.get("旧票价范围", "")
            kn, ko = r.get("已知新票价", ""), r.get("已知旧票价", "")
            if "–" in nr or "–" in orr or kn or ko:
                i, j = sorted((sidx[r["起点"]], sidx[r["终点"]]))
                extra[f"{i},{j}"] = [nr, orr, kn, ko]

    data = {
        "nodes": [sidx[s] for s in station_of],
        "stations": stations,
        "lines": line_names,
        "edges": E,
        "line5": args.line5 if args.line5 in lidx else "",
        "extra": extra,
        "hasPred": has_pred,
        "source": args.source_label or (
            "里程已用官方票价校准" if fitted else "里程来自维基百科和车站位置估算，尚未用官方票价校准"),
        "built": date.today().isoformat(),
    }
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    repo = (f'源码与数据：<a href="{args.repo}" target="_blank" rel="noopener">{args.repo}</a>'
            if args.repo else "")
    html = TEMPLATE.replace("__TITLE__", args.title).replace("__REPO__", repo).replace("__DATA__", js)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"已生成 {args.output}：{len(stations)} 个车站，{len(E)} 段，"
          f"{'含' if has_pred else '不含'}票价范围数据（{os.path.getsize(args.output) / 1024:.0f} KB）")


TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{
  --bg:#f6f5f1; --card:#ffffff; --ink:#1d1d1b; --muted:#6b6a66; --line:#e4e2dc;
  --accent:#c8102e; --accent-soft:#fbe9ec; --ok:#2f7d4f; --warn:#a15c00; --warn-soft:#fff4e0;
}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]){
    --bg:#141413; --card:#1f1f1d; --ink:#ecebe6; --muted:#a3a19a; --line:#34332f;
    --accent:#ff5a6e; --accent-soft:#3a1d22; --ok:#6fcf97; --warn:#f0b35a; --warn-soft:#3a2c14;
  }
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
  font:15px/1.55 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}
main{max-width:760px;margin:0 auto;padding:28px 16px 48px}
h1{font-size:22px;margin:0 0 4px;letter-spacing:.02em}
.sub{color:var(--muted);font-size:13px;margin-bottom:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px}
.form{display:grid;grid-template-columns:1fr auto 1fr auto;gap:10px;align-items:end}
label{display:block;font-size:12px;color:var(--muted);margin-bottom:4px}
.field{position:relative}
input{width:100%;font:inherit;padding:10px 12px;border:1px solid var(--line);border-radius:10px;
  background:var(--bg);color:var(--ink);outline:none}
input:focus{border-color:var(--accent)}
button{font:inherit;border:0;border-radius:10px;padding:10px 16px;cursor:pointer}
.swap{background:transparent;color:var(--muted);border:1px solid var(--line);padding:10px 12px}
.go{background:var(--accent);color:#fff;font-weight:600}
.sugg{position:absolute;left:0;right:0;top:100%;z-index:5;margin-top:4px;background:var(--card);
  border:1px solid var(--line);border-radius:10px;max-height:260px;overflow:auto;display:none;
  box-shadow:0 8px 24px rgba(0,0,0,.12)}
.sugg div{padding:8px 12px;cursor:pointer}
.sugg div.on,.sugg div:hover{background:var(--accent-soft)}
.err{color:var(--accent);margin-top:12px;font-size:14px}
#result{margin-top:16px}
.fares{display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px}
.fare{border:1px solid var(--line);border-radius:12px;padding:14px}
.fare .k{font-size:12px;color:var(--muted)}
.fare .v{font-size:30px;font-weight:700;line-height:1.2;margin-top:2px}
.fare .v small{font-size:15px;font-weight:500;margin-left:2px}
.fare .n{font-size:12px;margin-top:4px;color:var(--muted);min-height:18px}
.fare.new .v{color:var(--accent)}
.tag{display:inline-block;font-size:12px;padding:1px 8px;border-radius:99px}
.tag.ok{background:color-mix(in srgb,var(--ok) 15%,transparent);color:var(--ok)}
.tag.warn{background:var(--warn-soft);color:var(--warn)}
.meta{display:flex;flex-wrap:wrap;gap:6px 18px;margin:14px 0 4px;color:var(--muted);font-size:13px}
.meta b{color:var(--ink)}
.route{margin-top:14px;border-top:1px solid var(--line);padding-top:12px}
.route-tip{font-size:12px;color:var(--muted);margin-bottom:4px}
.seg{display:grid;grid-template-columns:86px 1fr auto;gap:10px;padding:8px 0;align-items:start}
.seg+.seg{border-top:1px dashed var(--line)}
.ln{font-size:12px;font-weight:600;padding:3px 8px;border-radius:6px;color:#fff;text-align:center}
.st{font-size:14px}
.st .via{color:var(--muted);font-size:12px;margin-top:2px}
.km{color:var(--muted);font-size:13px;white-space:nowrap}
.note{margin-top:14px;font-size:12px;color:var(--muted)}
.rules{margin-top:18px;font-size:13px;color:var(--muted)}
.rules table{border-collapse:collapse;margin-top:6px;width:100%}
.rules td,.rules th{border:1px solid var(--line);padding:4px 8px;text-align:center}
.rules th{font-weight:600;color:var(--ink)}
.from-list{margin-top:16px}
.from-list table{width:100%;border-collapse:collapse;font-size:13px}
.from-list th,.from-list td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:right}
.from-list th:first-child,.from-list td:first-child{text-align:left}
.from-list tr:hover td{background:var(--accent-soft);cursor:pointer}
.disclaimer{font-size:12px;color:var(--warn);background:var(--warn-soft);border-radius:8px;padding:6px 10px;margin:-8px 0 16px}
footer{margin-top:28px;font-size:12px;color:var(--muted);border-top:1px solid var(--line);padding-top:12px}
footer a{color:inherit}
details summary{cursor:pointer;color:var(--muted);font-size:13px;margin-top:16px}
@media (max-width:620px){
  .form{grid-template-columns:1fr auto}
  .form .f2{grid-column:1/2}
  .go{grid-column:1/-1}
  .fares{grid-template-columns:1fr 1fr}
  .fare.diff{grid-column:1/-1}
  .seg{grid-template-columns:72px 1fr}
  .seg .km{grid-column:2}
}
</style>
</head>
<body>
<main>
  <h1>__TITLE__</h1>
  <div class="sub" id="sub"></div>
  <div class="disclaimer">非官方工具。票价按估算里程计算，可能与实际相差 1 元，请以 Metro大都会 App 或车站票价表为准。</div>

  <div class="card">
    <div class="form">
      <div class="field"><label for="a">起点</label><input id="a" placeholder="输入站名，如 莘庄" autocomplete="off"><div class="sugg"></div></div>
      <button class="swap" id="swap" title="交换起终点">⇄</button>
      <div class="field f2"><label for="b">终点</label><input id="b" placeholder="输入站名，如 人民广场" autocomplete="off"><div class="sugg"></div></div>
      <button class="go" id="go">查询</button>
    </div>
    <div class="err" id="err"></div>
  </div>

  <div id="result"></div>

  <details>
    <summary>票价规则</summary>
    <div class="rules">
      <table>
        <tr><th>里程（km）</th><th>新票价（2026-12-01 起）</th><th>里程（km）</th><th>旧票价</th></tr>
        <tr><td>0–4</td><td>3</td><td>0–6</td><td>3</td></tr>
        <tr><td>4–8</td><td>4</td><td>6–16</td><td>4</td></tr>
        <tr><td>8–12</td><td>5</td><td>16–26</td><td>5</td></tr>
        <tr><td>12–16</td><td>6</td><td>26–36</td><td>6</td></tr>
        <tr><td>16–23</td><td>7</td><td>36–46</td><td>7</td></tr>
        <tr><td>23–30</td><td>8</td><td colspan="2" rowspan="4">之后每 10 km 加 1 元</td></tr>
        <tr><td>30–40</td><td>9</td></tr>
        <tr><td>40–50</td><td>10</td></tr>
        <tr><td>50 以上</td><td>每 15 km 加 1</td></tr>
      </table>
      <p>按最短路径里程计价。旧规则下仅乘 5 号线优惠 1 元。不含磁浮线、金山铁路、市域机场线。</p>
    </div>
  </details>
  <footer>
    <p>数据来源：车站与线路走向整理自百度地图地铁数据；站间里程部分取自维基百科各线路条目（<a href="https://creativecommons.org/licenses/by-sa/4.0/deed.zh-hans" target="_blank" rel="noopener">CC BY-SA 4.0</a>），其余按车站位置估算。票价规则依据上海市 2026 年 12 月 1 日起实施的轨道交通票价调整方案。</p>
    <p>本页面与上海申通地铁集团无关。__REPO__</p>
  </footer>
</main>

<script>
const D = __DATA__;
const NEW_B = [4,8,12,16,23,30,40,50]; while (NEW_B[NEW_B.length-1] < 400) NEW_B.push(NEW_B[NEW_B.length-1]+15);
const OLD_B = [6]; while (OLD_B[OLD_B.length-1] < 400) OLD_B.push(OLD_B[OLD_B.length-1]+10);
// 恰在边界上的里程算低档（与 fit_distances.py 默认 --boundary upper 一致）
const fareOf = (d, B) => { let k = 0; while (k < B.length && d > B[k] + 1e-9) k++; return 3 + k; };
const margin = (d, B) => Math.min(...B.map(b => Math.abs(b - d)));

// ---------- 图 ----------
const N = D.nodes.length, adj = Array.from({length:N}, () => []), adj5 = Array.from({length:N}, () => []);
const line5 = D.line5 ? D.lines.indexOf(D.line5) : -1;
D.edges.forEach(([u,v,d,ls], i) => { adj[u].push([v,d,i]); adj[v].push([u,d,i]);
  if (line5 >= 0 && ls.length && ls.every(l => l === line5)) { adj5[u].push([v,d,i]); adj5[v].push([u,d,i]); } });
const nodesOf = D.stations.map(() => []);
D.nodes.forEach((s, n) => nodesOf[s].push(n));

function dijkstra(srcs, G = adj){
  const dist = new Float64Array(N).fill(Infinity), prev = new Int32Array(N).fill(-1), pe = new Int32Array(N).fill(-1);
  const heap = []; const push = (d,n) => { heap.push([d,n]); let i = heap.length-1;
    while (i > 0) { const p = (i-1)>>1; if (heap[p][0] <= heap[i][0]) break; [heap[p],heap[i]] = [heap[i],heap[p]]; i = p; } };
  const pop = () => { const top = heap[0], last = heap.pop(); if (heap.length) { heap[0] = last; let i = 0;
    for(;;){ let l = 2*i+1, r = l+1, m = i; if (l < heap.length && heap[l][0] < heap[m][0]) m = l;
      if (r < heap.length && heap[r][0] < heap[m][0]) m = r; if (m === i) break; [heap[m],heap[i]] = [heap[i],heap[m]]; i = m; } } return top; };
  srcs.forEach(s => { dist[s] = 0; push(0, s); });
  while (heap.length){
    const [d,u] = pop(); if (d > dist[u]) continue;
    for (const [v,w,ei] of G[u]) if (d + w < dist[v] - 1e-12) { dist[v] = d + w; prev[v] = u; pe[v] = ei; push(dist[v], v); }
  }
  return {dist, prev, pe};
}

function route(sa, sb){
  const r = dijkstra(nodesOf[sa]);
  let t = -1; nodesOf[sb].forEach(n => { if (t < 0 || r.dist[n] < r.dist[t]) t = n; });
  if (t < 0 || !isFinite(r.dist[t])) return null;
  const path = [];   // [from, to, edgeIndex]
  for (let n = t; r.prev[n] >= 0; n = r.prev[n]) path.unshift([r.prev[n], n, r.pe[n]]);
  // 按线路分段：尽量沿用同一条线（共线区段不算换乘）
  const segs = [];
  for (const [u,v,ei] of path){
    const ls = D.edges[ei][3], d = D.edges[ei][2];
    const cur = segs[segs.length-1];
    if (cur && ls.length === 0 && cur.lines.length === 0) { cur.to = v; cur.km += d; cur.stops.push(v); continue; }
    const common = cur ? cur.lines.filter(l => ls.includes(l)) : [];
    if (cur && common.length) { cur.lines = common; cur.to = v; cur.km += d; cur.stops.push(v); }
    else segs.push({lines: ls.slice(), from: u, to: v, km: d, stops: [u, v]});
  }
  const only5 = line5 >= 0 && path.length > 0 && path.every(([,,ei]) => {
    const ls = D.edges[ei][3]; return ls.length && ls.every(l => l === line5); });
  return {km: r.dist[t], segs, only5};
}

// ---------- 线路配色 ----------
const LINE_COLORS = {"1":"#e4002b","2":"#97d700","3":"#ffd100","4":"#5f259f","5":"#ac4fc6","6":"#d71671",
  "7":"#ff6900","8":"#0094d8","9":"#71c5e8","10":"#c1a7e2","11":"#76232f","12":"#007b5f","13":"#ef95cf",
  "14":"#827a04","15":"#bca886","16":"#2cd5c4","17":"#c09c83","18":"#c4984f","19":"#ff8c69","21":"#7a6f9b"};
const lineColor = name => { const m = /(\d+)/.exec(name || ""); return (m && LINE_COLORS[m[1]]) || "#777"; };
const stationName = n => D.stations[D.nodes[n]];

// ---------- 页面 ----------
const $ = id => document.getElementById(id);
$("sub").textContent = `${D.stations.length} 个车站 · ${D.source} · 更新于 ${D.built}`;

function setupSuggest(input){
  const box = input.parentElement.querySelector(".sugg"); let items = [], on = -1;
  const render = () => { box.innerHTML = items.map((s,i) => `<div class="${i===on?"on":""}" data-i="${i}">${s}</div>`).join("");
    box.style.display = items.length ? "block" : "none"; };
  input.addEventListener("input", () => {
    const q = input.value.trim(); on = -1;
    if (!q) { items = []; render(); return; }
    const starts = D.stations.filter(s => s.startsWith(q)), contains = D.stations.filter(s => !s.startsWith(q) && s.includes(q));
    items = starts.concat(contains).slice(0, 12); render();
  });
  input.addEventListener("keydown", e => {
    if (box.style.display !== "block") { if (e.key === "Enter") query(); return; }
    if (e.key === "ArrowDown") { on = Math.min(on+1, items.length-1); render(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { on = Math.max(on-1, 0); render(); e.preventDefault(); }
    else if (e.key === "Enter") { if (on >= 0) input.value = items[on]; items = []; render(); e.preventDefault();
      if (input.id === "a") $("b").focus(); else query(); }
    else if (e.key === "Escape") { items = []; render(); }
  });
  box.addEventListener("mousedown", e => { const d = e.target.closest("div[data-i]"); if (!d) return;
    input.value = items[+d.dataset.i]; items = []; render(); e.preventDefault();
    if (input.id === "a") $("b").focus(); else query(); });
  input.addEventListener("blur", () => setTimeout(() => { items = []; render(); }, 100));
}
setupSuggest($("a")); setupSuggest($("b"));
$("swap").onclick = () => { [$("a").value, $("b").value] = [$("b").value, $("a").value]; if ($("a").value && $("b").value) query(); };
$("go").onclick = () => query();

function resolve(q){
  q = q.trim(); if (!q) return -1;
  let i = D.stations.indexOf(q); if (i >= 0) return i;
  const hits = D.stations.filter(s => s.includes(q));
  return hits.length === 1 ? D.stations.indexOf(hits[0]) : (hits.length ? -2 : -1);
}

function fareCard(cls, label, fare, rng, known, note){
  let n = note || "";
  if (known) n = `<span class="tag ok">官方 ${known} 元</span>`;
  else if (rng && rng.includes("–")) n = `<span class="tag warn">可能 ${rng} 元</span>`;
  return `<div class="fare ${cls}"><div class="k">${label}</div><div class="v">${fare}<small>元</small></div><div class="n">${n}</div></div>`;
}

function query(){
  $("err").textContent = "";
  const qa = $("a").value, qb = $("b").value;
  const a = resolve(qa), b = qb.trim() ? resolve(qb) : null;
  if (a < 0) { $("err").textContent = a === -2 ? `"${qa}" 匹配到多个车站，请从下拉列表中选择` : `找不到车站 "${qa}"`; return; }
  if (b === null) { showFrom(a); return; }
  if (b < 0) { $("err").textContent = b === -2 ? `"${qb}" 匹配到多个车站，请从下拉列表中选择` : `找不到车站 "${qb}"`; return; }
  if (a === b) { $("err").textContent = "起点和终点相同"; return; }
  const r = route(a, b);
  if (!r) { $("err").textContent = "两站之间不连通"; return; }
  try { history.replaceState(null, "", "#" + encodeURIComponent(D.stations[a]) + "/" + encodeURIComponent(D.stations[b])); } catch(e) {}

  const fn = fareOf(r.km, NEW_B), fo = fareOf(r.km, OLD_B) - (r.only5 ? 1 : 0);
  const key = a < b ? `${a},${b}` : `${b},${a}`, x = D.extra[key] || ["","","",""];
  const diff = fn - fo;
  const m = margin(r.km, NEW_B);
  const transfers = r.segs.filter(s => s.lines.length).length - 1;

  let segHtml = r.segs.map(s => {
    const name = s.lines.length ? s.lines.map(l => D.lines[l]).join(" / ") : "换乘通道";
    const color = s.lines.length ? lineColor(D.lines[s.lines[0]]) : "#888";
    const n = s.stops.length - 1;
    return `<div class="seg"><div class="ln" style="background:${color}">${name}</div>
      <div class="st">${stationName(s.from)} → ${stationName(s.to)}<div class="via">${n} 站</div></div>
      <div class="km">${s.km.toFixed(2)} km</div></div>`;
  }).join("");

  $("result").innerHTML = `<div class="card">
    <div class="fares">
      ${fareCard("new", "新票价", fn, x[0], x[2])}
      ${fareCard("old", "旧票价", fo, x[1], x[3], r.only5 ? "含 5 号线内部优惠" : "")}
      <div class="fare diff"><div class="k">差额</div><div class="v">${diff >= 0 ? "+" : ""}${diff}<small>元</small></div>
        <div class="n">${fo ? "涨幅 " + Math.round(diff / fo * 100) + "%" : ""}</div></div>
    </div>
    <div class="meta">
      <span>计费里程 <b>${r.km.toFixed(2)} km</b></span>
      <span>换乘 <b>${Math.max(transfers,0)}</b> 次</span>
      <span>离新票价档位边界 <b>${m.toFixed(2)} km</b></span>
    </div>
    <div class="route"><div class="route-tip">ⓘ 以下路线仅用于计算计费里程，不代表实际换乘推荐</div>${segHtml}</div>
    ${m < 0.5 && !x[2] ? `<div class="note">⚠ 里程离档位边界不到 0.5 km，票价可能有 1 元出入，建议以官方查询为准。</div>` : ""}
  </div>`;
}

function showFrom(a){
  const r = dijkstra(nodesOf[a]), r5 = line5 >= 0 ? dijkstra(nodesOf[a], adj5) : null;
  const rows = D.stations.map((s, i) => {
    if (i === a) return null;
    const d = Math.min(...nodesOf[i].map(n => r.dist[n]));
    const d5 = r5 ? Math.min(...nodesOf[i].map(n => r5.dist[n])) : Infinity;
    return isFinite(d) ? [s, d, d5 <= d + 1e-6] : null;
  }).filter(Boolean).sort((p, q) => p[1] - q[1]);
  $("result").innerHTML = `<div class="card from-list"><div style="margin-bottom:8px">从 <b>${D.stations[a]}</b> 出发到全网各站（按最短里程，点击行查看计费路线）</div>
    <table><tr><th>终点</th><th>里程 km</th><th>新票价</th><th>旧票价</th><th>差额</th></tr>
    ${rows.map(([s,d,o5]) => { const fn = fareOf(d,NEW_B), fo = fareOf(d,OLD_B) - (o5 ? 1 : 0);
      return `<tr data-s="${s}"><td>${s}</td><td>${d.toFixed(2)}</td><td>${fn}</td><td>${fo}</td><td>+${fn-fo}</td></tr>`; }).join("")}
    </table></div>`;
  $("result").querySelectorAll("tr[data-s]").forEach(tr => tr.onclick = () => { $("b").value = tr.dataset.s; query(); window.scrollTo({top:0, behavior:"smooth"}); });
}

// 支持 #起点/终点 直接打开
(function(){
  const h = decodeURIComponent(location.hash.slice(1)); if (!h) return;
  const [p, q] = h.split("/"); if (p) $("a").value = p; if (q) $("b").value = q; if (p) query();
})();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
