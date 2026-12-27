#!/usr/bin/env python3
"""calibrate_nodes.sh の結果から、ノード数ごとの接触の多さを表にする (標準ライブラリのみ)。"""
import glob
import os
import statistics

ROOT, T = "experiments/results/node_calib", 16080
out = []
for d in glob.glob(f"{ROOT}/*_n*"):
    f = glob.glob(f"{d}/*_ConnectivityONEReport.txt")
    if not f or not os.path.exists(f"{d}/status"):
        continue
    sc, n = os.path.basename(d).rsplit("_n", 1)
    N = int(n)
    up, dur, cnt = {}, [], 0
    for l in open(f[0]):
        r = l.split()
        if len(r) < 5 or l.startswith("#"):
            continue
        key = (r[2], r[3]) if r[2] < r[3] else (r[3], r[2])
        if r[4] == "up":
            up[key] = float(r[0]); cnt += 1
        elif key in up:
            dur.append(float(r[0]) - up.pop(key))
    out.append((sc, N, 2 * cnt / N / (T / 60), statistics.median(dur) if dur else float("nan")))
for sc, N, c, m in sorted(out):
    print(f"{sc:9} ノード数 {N:4d}   接触 {c:6.2f} 回/人/分   接触時間の中央値 {m:6.1f} 秒")
