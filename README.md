# 上海地铁票价查询

**在线查询：https://liujinmarshall.github.io/shanghai-metro-fare/**

非官方工具，按估算里程和 2026-12-01 起实施的新票价规则计算新、旧票价，结果可能与实际相差 1 元，请以 Metro大都会 App 或车站票价表为准。

## 计费里程反推

用一批**官方票价**，把站间距初值（维基百科、环评报告等）修正成与所有票价一致的**计费里程**，再用它计算全网任意两站的新票价。

依赖：Python 3.9+、`numpy`、`scipy`（`pip install numpy scipy`）

## 全网站间距数据（edges.csv）

已整理好的 `edges.csv` 覆盖 19 条线、415 个车站、506 个区段（截至 2026-10 百度地铁数据），不含磁浮线、金山铁路、市域机场线。`source` 列标明每段里程的来源：

- `wiki`（344 段）：维基百科各线路车站表里的里程，1、2、3、5、6、7、8、11、16、浦江线全线，9、10、17、18 号线大部分
- `coord`（162 段）：车站坐标直线距离 × 弯曲系数 1.019（用有维基数据的区段标定）。4 号线大部分，12、13、14、15 号线全线，以及 9、10、17、18 号线的少数区段。单段误差可能有 ±0.3 km，整条路径会部分抵消，反推时会被官方票价修正

重新生成：

```bash
python3 wiki_to_csv.py          # wiki/l*.txt → wiki_distances.csv
mkdir -p raw && curl -L -o raw/city-289.json https://raw.githubusercontent.com/xiedajian/subway-map/main/data/city-289.json
python3 build_network.py raw/city-289.json --wiki wiki_distances.csv -o edges.csv
```

- 车站和线路走向来自 [xiedajian/subway-map](https://github.com/xiedajian/subway-map) 整理的百度地图地铁数据（版权归百度，仅限个人学习使用，本仓库不包含原始数据，需要时用上面的命令自行下载）
- 补充维基里程：在 `wiki/` 下新建或修改 `l<线号>.txt`，每行"站名 累计里程(米)"，不知道的写 `NA`；支线用 `l5b.txt` 这类文件名
- 同名车站视为换乘站；14 号线曹杨路、5 号线支线东川路等已合并。两个"国家会展中心"（2 号线原徐泾东、17 号线原诸光路）不是同一车站，换乘关系未确认，暂按不连通处理，17 号线那个叫 `国家会展中心(17号线)`
- 构建报告写在 `build_report.txt`

## 原理

- 票价按最短路径里程计费，每个票价对应一个里程区间。例如新规则下 6 元表示 12–16 km。
- 每条票价观测就是一个约束：最短路径上的站间距之和落在该区间内。
- 用线性规划找一组站间距，在满足全部约束的前提下尽量少偏离初值。
- 最短路径本身取决于站间距，所以迭代求解：求路径 → 解 LP → 重新求路径，直到稳定。路径约束不全时用割平面补上。
- 和其他数据冲突的票价（录错、站名对错、特殊计价）会被自动找出并剔除，单独列出。
- 求出可行域后，用一批可行解样本判断全网每个站对的票价是"确定"的还是"还可能是 X–Y 元"。

## 输入文件（UTF-8 CSV，Excel 另存为"CSV UTF-8"即可）

**edges.csv**：站间距初值，每条线相邻两站一行

```
line,from,to,distance_km
1号线,莘庄,外环路,1.43
1号线,外环路,莲花路,1.32
...
```

- **同名车站自动视为换乘站**。全网站名要统一写法，比如"上海火车站"不能一处写成"上海站"。
- 支线（如 10 号线、11 号线）照常逐段写，分叉站同名即可。
- 两条线共线的区段（如 3、4 号线宝山路—虹桥路）会自动合并为同一段里程。

**fares.csv**：官方票价

```
origin,destination,fare,scheme
莘庄,人民广场,6,new
莘庄,人民广场,5,old
```

- `scheme`：`new` 是 2026-12-01 起的新票价，`old` 是之前的旧票价，不填默认 `new`。
- 新旧两套可以混用，档位边界错开，能互相收紧范围。
- 旧规则下"仅乘 5 号线优惠 1 元"会自动处理，线路名默认是 `5号线`，可用 `--line5` 修改。

**transfers.csv**（可选）：额外连接，距离固定、不参与反推

```
from,to,distance_km
上海火车站@1号线,上海火车站@3号线,0
```

**split.txt**（可选）：不按同名合并的车站，每行一个站名。合并后的节点会改名为 `站名@线路`，可以再在 transfers.csv 里给它们加连接。

## 运行

```bash
python3 fit_distances.py --edges edges.csv --fares fares.csv --out out
```

| 参数 | 说明 |
|---|---|
| `--boundary upper/lower` | 里程正好落在档位边界（如 4.00 km）时算低档还是高档，默认 `upper` 算低档。不确定的话两种各跑一次，看 conflicts 哪个少 |
| `--max-dev 0.3` `--max-abs-dev 0.5` | 每段里程最多偏离初值多少（比例和绝对值取较大者） |
| `--no-ranges` | 不逐段求里程范围，快很多，票价预测仍然可用 |
| `--keep-conflicts` | 只报告冲突、不自动剔除 |
| `--suggest 40` | 建议补查的站对数量 |

全网规模（约 500 站、5000 条票价）：`--no-ranges` 约 1–2 分钟，完整运行约 5–10 分钟。

## 输出（`out/`）

| 文件 | 内容 |
|---|---|
| `fitted_edges.csv` | 每段的初值、反推值、可行范围。"无票价覆盖"的段没有任何票价经过，保持初值 |
| `predicted_fares.csv` | 全网所有站对：反推里程、新票价、旧票价、新旧差额。每种票价附可能范围（只有一个数即为确定）和已知的官方票价。旧票价已扣除 5 号线内部优惠 |
| `conflicts.csv` | 与其他数据冲突的票价及差距。差距大的多半是录错，差距小的可能是档位边界规则或换乘拓扑有问题 |
| `to_query.csv` | 最值得去官方查询的站对，查到后加进 fares.csv 再跑一次 |

## 查询票价

```bash
python3 query_fare.py 莘庄 人民广场     # 两站之间
python3 query_fare.py 莘庄             # 从该站到全网所有站，按里程排序
python3 query_fare.py                 # 交互模式
```

站名支持部分匹配。结果文件默认读 `out/predicted_fares.csv`，可用 `--file` 指定。输出示例：

```
甲站 → 三线15  27.040 km  |  新 8 元  |  旧 6 元（可能 5–6 元）  |  差额 +2
```

## 网页查询

```bash
python3 make_web.py          # 读 out/fitted_edges.csv 和 out/predicted_fares.csv，生成 票价查询.html
python3 make_web.py --edges edges.csv --predicted none --repo https://github.com/liujinmarshall/shanghai-metro-fare -o index.html   # 更新线上页面
```

双击 `票价查询.html` 用浏览器打开即可，不需要联网和服务器，手机上也能用。功能：

- 输入站名有下拉提示，支持部分匹配，回车或点"查询"
- 显示新票价、旧票价、差额，以及计费里程、换乘次数、乘车路线（各段线路和里程）
- 有官方票价的显示官方价，票价不确定的显示"可能 X–Y 元"，里程离档位边界不到 0.5 km 会提醒
- 只填起点，列出到全网各站的里程和票价，点击某行看路线
- 网址末尾加 `#莘庄/人民广场` 可直接打开某个查询，方便收藏

还没反推时，也可以直接用初值生成：`python3 make_web.py --edges edges.csv`，页面会注明"未反推，仅为初值估算"。重新反推后再运行一次 make_web.py 即可更新。

## 建议流程

1. 从维基整理 edges.csv（初值精度 0.01 km 即可）。
2. 收集几百到几千条官方票价。车站张贴的票价表一张就覆盖一个站到全网，最高效。
3. 运行，先处理 conflicts.csv 里的问题，通常是站名不一致或虚拟换乘没建对。
4. 按 to_query.csv 补查，重复运行，直到 predicted_fares.csv 里不确定的站对足够少。

## 已知限制

- **虚拟换乘**（上海火车站、南京西路、虹桥2号航站楼、长清路、曹杨路）：计价时是否连通、出站步行是否计里程，需要用官方票价验证。可以先按同名合并跑一遍，看这几个站附近有没有冲突。
- 反推得到的是"与票价一致"的里程，不一定等于官方表里的精确数字。相邻小段之间可以互相挪动，只要和不变，票价就不受影响。
- 只适用于新票价机制覆盖的线路，不含磁浮、金山铁路、市域机场线。

## 测试

`make_demo.py` 生成一个已知真实里程的模拟线网，可以检验反推效果：

```bash
python3 make_demo.py
python3 fit_distances.py --edges demo/edges.csv --fares demo/fares.csv --out demo/out --truth demo/edges_truth.csv
```

## 许可

- 代码：MIT
- 维基百科来源的里程数据：CC BY-SA 4.0
- 车站与线路数据整理自百度地图，仅供个人学习，不得商用
