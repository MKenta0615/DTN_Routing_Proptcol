#!/usr/bin/env python3
"""sample_stacks.sh が集めたスタックを集計する。
使い方: python3 experiments/summarize_stacks.py <stacks.txt>
1サンプル = 1回のスタック抜き取り。
 - 先頭(いま実行中の関数)の内訳
 - 自分のコード(routing/core/interfaces/report/movement)で最初に出る行の内訳
 - その関数をどこから呼んでいるか(上位の routing/core フレーム)
"""
import collections
import re
import sys

blocks = [b for b in open(sys.argv[1]).read().split("----") if "at " in b]
n = len(blocks)
top = collections.Counter()
mine = collections.Counter()
callers = collections.Counter()
mycode = re.compile(r"\b(routing|core|interfaces|report|movement|input)\.")
for b in blocks:
    frames = [l.strip()[3:] for l in b.splitlines() if l.strip().startswith("at ")]
    if not frames:
        continue
    top[frames[0]] += 1
    mine_frames = [f for f in frames if mycode.search(f)]
    if mine_frames:
        mine[mine_frames[0]] += 1
        callers[" <- ".join(f.split("(")[0] for f in mine_frames[:3])] += 1

def show(title, c, k=10):
    print(f"\n== {title} (全{n}回)")
    for key, v in c.most_common(k):
        print(f"{v:4d} ({100*v/n:4.1f}%)  {key}")

show("先頭フレーム", top)
show("自分のコードで最初のフレーム", mine)
show("呼び出し元の連なり", callers, 6)
