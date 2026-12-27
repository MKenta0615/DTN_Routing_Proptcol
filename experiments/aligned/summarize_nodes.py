#!/usr/bin/env python3
"""ノード数を変えた比較実験の集計 (標準ライブラリのみ)。
python3 experiments/aligned/summarize_nodes.py [結果ディレクトリ(既定 experiments/results/aligned_nodes)]
出力: 場面×ノード数ごとに、新しい接触の多さと、3手法の配送率・5分以内・オーバーヘッド・電池切れの割合 (シードの平均±標準偏差)。
"""
import glob
import os
import statistics
import sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else "experiments/results/aligned_nodes"
ROUT = ["E_ProphetRouter", "ProphetV2Router", "ProphetRouterFuzzy"]
CONTACT_WINDOW = 16080          # 接触の多さは最初の4.5時間で測る (make_inputs と同じ)


def rows(path):
    return [l.split() for l in open(path) if l.strip() and not l.startswith("#")]


def one(d, n):
    f = lambda s: glob.glob(os.path.join(d, f"*_{s}.txt"))[0]
    ms = dict(l.strip().split(": ", 1) for l in open(f("MessageStatsReport")) if ": " in l)
    created = int(ms["created"])
    lat = [float(r[4]) for r in rows(f("DeliveredMessagesReport"))]
    last, cur, t = {}, {}, None
    for l in open(f("EnergyLevelReport")):
        if l.startswith("["):
            t, cur = int(l[1:l.index("]")]), {}
            last[t] = cur
        elif len(l.split()) == 2:
            k, v = l.split()
            cur[k] = float(v)
    energy = list(last[max(last)].values())
    ups = sum(1 for r in rows(f("ConnectivityONEReport")) if r[4] == "up" and float(r[0]) <= CONTACT_WINDOW)
    return dict(delivery=len(lat) / created, within5=sum(x <= 300 for x in lat) / created,
                overhead=float(ms["overhead_ratio"]), dead=sum(v <= 0 for v in energy) / len(energy),
                contacts=2 * ups / n / (CONTACT_WINDOW / 60))


def ms(xs, scale=1.0, nd=1):
    return f"{statistics.mean(xs) * scale:.{nd}f}±{statistics.stdev(xs) * scale:.{nd}f}" if len(xs) > 1 else f"{xs[0] * scale:.{nd}f}"


cases = sorted({os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "*_n*"))},
               key=lambda c: (c.split("_n")[0], int(c.split("_n")[1])))
print(f"{'場面_ノード数':16}{'接触[回/人/分]':>14}  " + "".join(f"{r[:12]:>34}" for r in ROUT))
print(f"{'':16}{'':>14}  " + "".join(f"{'配送% / 5分% / OH / 電池切れ%':>34}" for _ in ROUT))
for c in cases:
    n = int(c.split("_n")[1]); res = {}
    for r in ROUT:
        for d in sorted(glob.glob(os.path.join(ROOT, c, r, "seed*"))):
            m = glob.glob(os.path.join(d, "*_MessageStatsReport.txt"))
            if m and "created:" in open(m[0]).read():
                res.setdefault(r, []).append(one(d, n))
    if len(res) < 3:
        print(f"{c:16} 未完了 {[(r, len(v)) for r, v in res.items()]}")
        continue
    k = [x["contacts"] for x in res[ROUT[0]]]
    cells = ""
    for r in ROUT:
        v = res[r]
        cells += f"{ms([x['delivery'] for x in v], 100) + ' / ' + ms([x['within5'] for x in v], 100) + ' / ' + ms([x['overhead'] for x in v], 1, 0) + ' / ' + ms([x['dead'] for x in v], 100, 0):>34}"
    print(f"{c:16}{ms(k):>14}  " + cells + f"   (シード数 {len(k)})")
