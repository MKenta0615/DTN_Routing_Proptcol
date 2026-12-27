#!/usr/bin/env python3
"""行動の時間帯ごとの配送率と接触量 (条件をそろえた実験, 3シードの平均)。
時間帯は「メッセージを作成した時刻」で分ける。接触は E-Prophet の実行の接続記録から数える。
使い方: リポジトリ直下で python3 experiments/aligned/analysis/phase_rates.py
"""
import glob
import statistics as st

R = "experiments/results/aligned_full"
ROUTERS = ["E_ProphetRouter", "ProphetV2Router", "ProphetRouterFuzzy"]
PHASES = {
    "sanga": [("入場", 1800, 6000), ("前半(着席)", 6000, 8760), ("ハーフタイム", 8760, 9660),
              ("後半(着席)", 9660, 12480), ("試合後(退場)", 12480, 14280)],
    "evac": [("0.5-1h", 1800, 3600), ("1-2h", 3600, 7200), ("2-4h", 7200, 14400), ("4-5.5h", 14400, 19800)],
}


def rows(path):
    return [l.split() for l in open(path) if not l.startswith("#")]


def one(pattern):
    fs = glob.glob(pattern)
    assert len(fs) == 1, pattern
    return fs[0]


for sc, phases in PHASES.items():
    print(sc)
    for name, a, b in phases:
        out = []
        for r in ROUTERS:
            v = []
            for s in (1, 2, 3):
                d = f"{R}/{sc}/{r}/seed{s}"
                made = {x[1] for x in rows(one(d + "/*CreatedMessagesReport.txt")) if a <= float(x[0]) < b}
                done = {x[1] for x in rows(one(d + "/*DeliveredMessagesReport.txt"))}
                v.append(100 * len(made & done) / len(made))
            out.append(st.mean(v))
        c = []
        for s in (1, 2, 3):
            f = one(f"{R}/{sc}/E_ProphetRouter/seed{s}/*ConnectivityONEReport.txt")
            ups = sum(1 for x in rows(f) if x[-1] == "up" and a <= float(x[0]) < b)
            c.append(ups * 2 / 300 / ((b - a) / 60))
        print(f"  {name:8s} 接触 {st.mean(c):5.2f}  E {out[0]:5.1f}  V2 {out[1]:5.1f}  F {out[2]:5.1f}")
