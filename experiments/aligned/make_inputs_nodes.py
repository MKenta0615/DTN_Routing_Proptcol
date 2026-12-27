#!/usr/bin/env python3
"""ノード数を変えた比較実験の入力を作る (標準ライブラリのみ)。
  神山祭: ノード数 20 / 40 / 80 / 150 (人の動きは ONE の FestivalMovement のまま)
  サンガ: 元の800ノードの軌跡をそのまま使う
メッセージは、make_inputs.py と同じ頻度(10秒に1通)・同じ作成時刻と大きさ。発信元と宛先は、その時刻に会場にいるノードから選ぶ。
使い方: python3 experiments/aligned/make_inputs_nodes.py [シード ...]   既定は 1 2 3
出力: experiments/aligned/inputs_full/events_<場面>_n<ノード数>_seed<シード>.txt
"""
import csv
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "inputs_full"
OUT.mkdir(exist_ok=True)
(OUT / ".gitignore").write_text("*\n")
T0, STEP = 1800, 10
FEST_END, SANGA_END = 32400, 16080


def write_events(path, seed, end, n, present):
    base = random.Random(seed)                # 時刻と大きさ: make_inputs.py と同じ
    pick = random.Random(seed * 1000 + 7)
    k = 0
    with open(path, "w") as f:
        for k, t in enumerate(range(T0, end - 1800, STEP)):
            size = base.randrange(100, 501) * 1000
            pool = [i for i in range(n) if present(i, t)]
            src, dst = pick.sample(pool, 2)
            f.write(f"{t} C R{k} {src} {dst} {size}\n")
    print(f"{path.name}: メッセージ {k + 1} 通")


for seed in [int(a) for a in sys.argv[1:]] or [1, 2, 3]:
    for n in (20, 40, 80, 150):
        write_events(OUT / f"events_festival_n{n}_seed{seed}.txt", seed, FEST_END, n, lambda i, t: True)
    with open(ROOT / f"crowd/out/sanga_presence_seed{seed}.csv") as f:
        pres = {int(r["node"]): (float(r["on_site_from"]), float(r["on_site_to"])) for r in csv.DictReader(f)}
    write_events(OUT / f"events_sanga_n800_seed{seed}.txt", seed, SANGA_END, 800, lambda i, t: pres[i][0] <= t <= pres[i][1])
