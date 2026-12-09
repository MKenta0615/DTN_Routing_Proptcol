#!/bin/bash
# 神山祭1日シミュレーション(500人)を1本実行する。
# 使い方: run_festival_one.sh <router> <seed>
# 環境変数: TAG(結果フォルダ名。既定 festival) / EXTRA(追加の設定ファイル。例 experiments/festival/w02.txt) / END_TIME
set -u
cd "$(dirname "$0")/.."
ROUTER="$1"; SEED="$2"
TAG="${TAG:-festival}"
OUT="experiments/results/${TAG}/$ROUTER/seed$SEED"
NAME="${TAG}_${ROUTER}_seed${SEED}"
BUILD="experiments/.build_festival"
TARGET="${END_TIME:-32400}"

MS="$OUT/${NAME}_MessageStatsReport.txt"
if [ -f "$MS" ] && grep -q '^created:' "$MS"; then
  ST=$(awk '/^sim_time:/{print int($2)}' "$MS")
  if [ "${ST:-0}" -ge "$((TARGET - 1))" ]; then echo "skip $NAME (done)"; exit 0; fi
fi

mkdir -p "$OUT"
{
  echo "Group.router = $ROUTER"
  echo "MovementModel.rngSeed = $SEED"
  echo "Scenario.name = $NAME"
  echo "Report.reportDir = $OUT/"
  [ -n "${END_TIME:-}" ] && echo "Scenario.endTime = $END_TIME"
} > "$OUT/override.txt"

echo "start $NAME"
# 設定は後ろが優先: 基本設定 -> 口コミ -> (追加) -> 実行ごとの上書き
java -Xmx1500m -XX:+UseSerialGC -Djava.util.Arrays.useLegacyMergeSort=true -cp "$BUILD:lib/*" core.DTNSim -b 1 \
  default_settings_Koyamafes_festival.txt experiments/festival/review.txt ${EXTRA:+"$EXTRA"} "$OUT/override.txt" > "$OUT/run.log" 2>&1
CODE=$?
if [ "$CODE" -ne 0 ] || grep -q "SimError\|Exception" "$OUT/run.log"; then
  for f in "$OUT/${NAME}"_*Report.txt; do [ -f "$f" ] && mv "$f" "$f.incomplete"; done
  echo "FAILED $NAME (exit $CODE)"; exit 1
fi
echo "end   $NAME (exit $CODE)"
