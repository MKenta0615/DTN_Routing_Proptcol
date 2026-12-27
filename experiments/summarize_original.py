#!/usr/bin/env python3
"""元の条件(各シナリオ固有の設定)で行った3手法の比較を、シードごと・平均±標準偏差で集計する。

  python3 experiments/summarize_original.py
入力: experiments/results/{sanga,evac,festival_scaled}/<router>/seed*/
出力: 標準出力と experiments/results/original_summary.csv
"""
import csv, glob, os, statistics

HERE = os.path.dirname(os.path.abspath(__file__))
SCEN = [("sanga", "sanga"), ("evac", "evac"), ("festival", "festival_scaled")]
ROUT = ["E_ProphetRouter", "ProphetV2Router", "ProphetRouterFuzzy"]


def rows(p):
    return [l.split() for l in open(p) if l.strip() and not l.startswith("#")]


def one(d):
    f = lambda s: glob.glob(os.path.join(d, f"*_{s}.txt"))[0]
    ms = dict(l.strip().split(": ", 1) for l in open(f("MessageStatsReport")) if ": " in l)
    created = int(ms["created"])
    lat = [float(r[4]) for r in rows(f("DeliveredMessagesReport"))]
    last, cur = {}, {}
    for l in open(f("EnergyLevelReport")):
        if l.startswith("["):
            cur = {}
            last[int(l[1:l.index("]")])] = cur
        elif len(l.split()) == 2:
            cur[l.split()[0]] = float(l.split()[1])
    en = list(last[max(last)].values())
    return dict(created=created, delivery=100 * len(lat) / created,
                within5=100 * sum(x <= 300 for x in lat) / created,
                lat_avg=statistics.mean(lat) if lat else float("nan"),
                overhead=float(ms["overhead_ratio"]), hop=float(ms["hopcount_avg"]),
                dead=100 * sum(v <= 0 for v in en) / len(en))


def ms(xs):
    return f"{statistics.mean(xs):.1f}±{statistics.stdev(xs):.1f}" if len(xs) > 1 else f"{xs[0]:.1f}"


out = []
for sc, dirn in SCEN:
    print(f"\n== {sc} ({dirn})")
    print("router               seeds  deliv%(per seed)         mean±sd    5min%      overhead   dead%   lat_avg(s)")
    for r in ROUT:
        res = {}
        for d in sorted(glob.glob(os.path.join(HERE, "results", dirn, r, "seed*"))):
            if glob.glob(os.path.join(d, "*_MessageStatsReport.txt")):
                res[os.path.basename(d)] = one(d)
        if not res:
            continue
        v = list(res.values())
        col = lambda k: [x[k] for x in v]
        per = " ".join(f"{x['delivery']:.1f}" for x in v)
        print(f"{r:20s} {len(v):3d}   {per:22s} {ms(col('delivery')):10s} {ms(col('within5')):10s} "
              f"{statistics.mean(col('overhead')):9.0f} {statistics.mean(col('dead')):6.1f}  {statistics.mean(col('lat_avg')):8.0f}")
        for s, x in res.items():
            out.append(dict(scenario=sc, router=r, seed=s, **x))
w = csv.DictWriter(open(os.path.join(HERE, "results", "original_summary.csv"), "w"), fieldnames=list(out[0]))
w.writeheader(); w.writerows(out)
