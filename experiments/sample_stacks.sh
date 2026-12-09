#!/bin/bash
# 実行中のシミュレーションが指定のシミュレーション時間に達したら、
# JVM のスタックを一定間隔で何回か抜き取り、どの関数に時間がかかっているかを調べる。
# 実行そのものには触らない(jstack で読むだけ)。
#
# 使い方: experiments/sample_stacks.sh <結果フォルダ(run.log のある場所)> [開始シミュレーション時間(既定 22500)] [回数(既定 150)] [間隔秒(既定 4)]
# 例:     experiments/sample_stacks.sh experiments/results/profile_fuzzy/ProphetRouterFuzzy/seed1
# 出力:   <結果フォルダ>/stacks.txt (生の抜き取り) と、終了時に標準出力へ集計
set -u
cd "$(dirname "$0")/.."
DIR="$1"; START="${2:-22500}"; N="${3:-150}"; GAP="${4:-4}"
LOG="$DIR/run.log"
OUT="$DIR/stacks.txt"

echo "waiting for sim time >= $START in $LOG"
while true; do
  [ -f "$DIR/sampled.txt" ] && { echo "already sampled"; exit 0; }
  if [ -f "$LOG" ]; then
    # run.log の行は「実時間 シミュレーション時間: 速さ」
    SIM=$(tail -n 1 "$LOG" | awk -F'[ :]+' '{print int($2)}')
    DONE=$(grep -c "All done" "$LOG")
    [ "$DONE" -gt 0 ] && { echo "run finished before reaching $START"; exit 1; }
    [ "${SIM:-0}" -ge "$START" ] && break
  fi
  sleep 30
done

# この結果フォルダの設定ファイルを使っている java プロセスを探す
PID=$(pgrep -f "$DIR/override.txt" | head -n 1)
if [ -z "$PID" ]; then echo "java process not found for $DIR"; exit 1; fi
echo "sampling pid $PID from sim time $(tail -n 1 "$LOG" | awk -F'[ :]+' '{print int($2)}')"

: > "$OUT"
for i in $(seq 1 "$N"); do
  kill -0 "$PID" 2>/dev/null || break
  {
    echo "#sample $i $(tail -n 1 "$LOG")"
    jstack "$PID" 2>/dev/null | awk '/^"main"/{f=1;n=0} f{print; n++} n>16{exit}'
    echo "----"
  } >> "$OUT"
  sleep "$GAP"
done
date > "$DIR/sampled.txt"
echo "sampled -> $OUT"
python3 experiments/summarize_stacks.py "$OUT"
