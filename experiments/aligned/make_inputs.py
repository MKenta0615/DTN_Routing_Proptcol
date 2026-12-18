#!/usr/bin/env python3
"""条件をそろえた比較実験の入力を作る (標準ライブラリのみ)。

3つの行動パターン(サンガ / 避難 / 神山祭)で、人の動き以外の条件を同じにする。
  * ノード数 300、時間 16080 秒
  * メッセージ: 1800〜14270 秒に10秒ごとに1通。作成時刻と大きさ(100〜500KB)は3つで同一。
    発信元と宛先は、その時刻に対象エリアにいるノードから一様に選ぶ。
  * サンガ: 800ノードの軌跡から300ノードを無作為抽出 / 避難: 軌跡の先頭16080秒
  * 神山祭: ONE の FestivalMovement をそのまま使う(軌跡ファイルは不要)
使い方: python3 experiments/aligned/make_inputs.py [seed]
  ※軌跡は crowd/out の seed<seed> を使う。
"""
import csv
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEED = int(sys.argv[1]) if len(sys.argv) > 1 else 1
# 第2引数 full: 各シナリオ本来の長さにし、メッセージは頻度(10秒に1通)をそろえる。出力は inputs_full/
FULL = len(sys.argv) > 2 and sys.argv[2] == "full"
OUT = Path(__file__).resolve().parent / ("inputs_full" if FULL else "inputs")
OUT.mkdir(exist_ok=True)
(OUT / ".gitignore").write_text("*\n")
N = 300
ENDS = {"sanga": 16080, "evac": 21600, "festival": 32400} if FULL else dict.fromkeys(["sanga", "evac", "festival"], 16080)
T0, STEP = 1800, 10                        # 最後のメッセージも有効期限30分をまるごと持つ


def write_trace(src, dst, idmap, END):
    with open(src) as f, open(dst, "w") as g:
        head = f.readline().split()
        head[1] = str(END)
        g.write(" ".join(head) + "\n")
        for line in f:
            t, i, x, y = line.split()
            if float(t) > END:
                break
            if int(i) in idmap:
                g.write(f"{t} {idmap[int(i)]} {x} {y}\n")


def write_events(name, present):
    base = random.Random(SEED)                # 時刻と大きさ: 全シナリオ共通
    pick = random.Random(SEED * 1000 + 7)     # 発信元・宛先
    with open(OUT / f"events_{name}_seed{SEED}.txt", "w") as f:
        for k, t in enumerate(range(T0, ENDS[name] - 1800, STEP)):
            size = base.randrange(100, 501) * 1000
            pool = [n for n in range(N) if present(n, t)]
            src, dst = pick.sample(pool, 2)
            f.write(f"{t} C R{k} {src} {dst} {size}\n")
    sizes = [sum(present(n, t) for n in range(N)) for t in (T0, 6000, 9000, 14000)]
    print(f"{name}: メッセージ {k + 1} 通, 対象ノード数 t={T0}/6000/9000/14000 -> {sizes}")


# サンガ
with open(ROOT / f"crowd/out/sanga_presence_seed{SEED}.csv") as f:
    pres = {int(r["node"]): (float(r["on_site_from"]), float(r["on_site_to"])) for r in csv.DictReader(f)}
chosen = sorted(random.Random(SEED).sample(sorted(pres), N))
idmap = {old: new for new, old in enumerate(chosen)}
write_trace(ROOT / f"crowd/out/sanga_trace_seed{SEED}.txt", OUT / f"trace_sanga_seed{SEED}.txt", idmap, ENDS["sanga"])
new_pres = {idmap[o]: pres[o] for o in chosen}
write_events("sanga", lambda n, t: new_pres[n][0] <= t <= new_pres[n][1])

# 避難 (自宅にいる間も端末はその場所にあるので、全ノードが対象)
write_trace(ROOT / f"crowd/out/evac_trace_seed{SEED}.txt", OUT / f"trace_evac_seed{SEED}.txt",
            {i: i for i in range(N)}, ENDS["evac"])
write_events("evac", lambda n, t: True)

# 神山祭
write_events("festival", lambda n, t: True)
