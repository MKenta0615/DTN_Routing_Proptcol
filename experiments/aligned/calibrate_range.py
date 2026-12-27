#!/usr/bin/env python3
"""calibrate_range.sh の結果から、通信範囲ごとの接触の多さを表にする (標準ライブラリのみ)。
  新しい接触 [回/人/分] = 2 x (接続が始まった回数) / ノード数 / 時間[分]
  接触時間の中央値 [秒] も出す。
"""
import glob
import os
import statistics

ROOT = "experiments/results/range_calib"
N, T = 300, 16080
for sc in ["sanga", "evac", "festival"]:
    print(f"== {sc}")
    out = []
    for d in glob.glob(f"{ROOT}/{sc}/r*"):
        f = glob.glob(f"{d}/*_ConnectivityONEReport.txt")
        if not f or not os.path.exists(f"{d}/status"):
            continue
        up, dur, n = {}, [], 0
        for l in open(f[0]):
            r = l.split()
            if len(r) < 5 or l.startswith("#"):
                continue
            key = (r[2], r[3]) if r[2] < r[3] else (r[3], r[2])
            if r[4] == "up":
                up[key] = float(r[0]); n += 1
            elif key in up:
                dur.append(float(r[0]) - up.pop(key))
        out.append((float(d.rsplit("/r", 1)[1]), 2 * n / N / (T / 60), statistics.median(dur) if dur else float("nan")))
    for R, c, m in sorted(out):
        print(f"  範囲 {R:6g} m   接触 {c:7.2f} 回/人/分   接触時間の中央値 {m:7.1f} 秒")
