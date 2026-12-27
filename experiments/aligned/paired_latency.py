#!/usr/bin/env python3
"""E-Prophet と ProphetV2 の両方が届けたメッセージだけで、遅延の中央値を比べる。

  python3 experiments/aligned/paired_latency.py
入力: experiments/results/aligned_full/<場面>/<手法>/seed*/  (DeliveredMessagesReport)
出力: 場面ごとの値 (3シードの平均)
"""
import glob
import os
import statistics as st

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "aligned_full")


def delays(sc, router, seed):
    path = glob.glob(os.path.join(ROOT, sc, router, f"seed{seed}", "*DeliveredMessagesReport.txt"))[0]
    out = {}
    for line in open(path):
        if not line.startswith("#"):
            p = line.split()
            out.setdefault(p[1], float(p[4]))
    return out


for sc in ["sanga", "evac", "festival"]:
    rows = []
    for seed in (1, 2, 3):
        e, v = delays(sc, "E_ProphetRouter", seed), delays(sc, "ProphetV2Router", seed)
        both = set(e) & set(v)
        rows.append((len(both), st.median(e[i] for i in both), st.median(v[i] for i in both)))
    n, me, mv = (st.mean(c) for c in zip(*rows))
    print(f"{sc:9s} common={n:.0f} median_E={me:.0f}s median_V2={mv:.0f}s")
