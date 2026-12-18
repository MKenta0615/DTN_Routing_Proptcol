#!/usr/bin/env python3
"""条件をそろえた比較実験の集計 (標準ライブラリのみ)。

python3 experiments/aligned/summarize.py [結果ディレクトリ(既定 experiments/results/aligned)]
出力: 画面の表と summary.csv (シナリオ x 手法 x シード)。
  人の動きの指標は ONE の接触レポートから計算する(1ノードが1分あたりに始めた接触の数、接触時間の中央値)。
"""
import csv
import glob
import os
import statistics
import sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else "experiments/results/aligned"
SCEN = ["sanga", "evac", "festival"]
ROUT = ["E_ProphetRouter", "ProphetV2Router", "ProphetRouterFuzzy"]
N = 300


def rows(path):
    return [l.split() for l in open(path) if l.strip() and not l.startswith("#")]


def one(d):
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
    up, dur, n_up = {}, [], 0
    for r in rows(f("ConnectivityONEReport")):     # 時刻 CONN a b up|down
        key = (r[2], r[3]) if r[2] < r[3] else (r[3], r[2])
        if r[4] == "up":
            up[key] = float(r[0])
            n_up += 1
        elif key in up:
            dur.append(float(r[0]) - up.pop(key))
    return dict(
        delivery=len(lat) / created, within5=sum(x <= 300 for x in lat) / created,
        lat_med=statistics.median(lat) if lat else float("nan"),
        lat_avg=statistics.mean(lat) if lat else float("nan"),
        overhead=float(ms["overhead_ratio"]), dropped=int(ms["dropped"]), hop=float(ms["hopcount_avg"]),
        battery=statistics.mean(energy), dead=sum(v <= 0 for v in energy) / len(energy),
        contacts_per_min=2 * n_up / N / (float(ms["sim_time"]) / 60), contact_med=statistics.median(dur) if dur else float("nan"),
        created=created)


out = []
for sc in SCEN:
    for r in ROUT:
        for d in sorted(glob.glob(os.path.join(ROOT, sc, r, "seed*"))):
            ms = glob.glob(os.path.join(d, "*_MessageStatsReport.txt"))
            if not ms or "created:" not in open(ms[0]).read():
                print("未完了:", d)
                continue
            out.append(dict(scenario=sc, router=r, seed=d.rsplit("seed", 1)[1], **one(d)))
if not out:
    sys.exit("完了した実行がありません")
with open(os.path.join(ROOT, "summary.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(out[0]))
    w.writeheader()
    w.writerows(out)
for k, v in out[0].items():
    if k in ("scenario", "router", "seed"):
        continue
    print(f"\n== {k}\n{'':<10}" + "".join(f"{r:>20}" for r in ROUT))
    for sc in SCEN:
        cells = []
        for r in ROUT:
            xs = [o[k] for o in out if o["scenario"] == sc and o["router"] == r]
            sd = f"±{statistics.stdev(xs):.3f}" if len(xs) > 1 else ""
            cells.append(f"{(f'{statistics.mean(xs):.3f}' + sd) if xs else '-':>20}")
        print(f"{sc:<10}" + "".join(cells))
