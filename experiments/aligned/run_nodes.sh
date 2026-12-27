#!/bin/bash
# ノード数を変えた比較実験: (神山祭 x ノード数) と サンガ800ノード、x 3手法 x シード。完了済みはスキップ。
#   python3 experiments/aligned/make_inputs_nodes.py   # 先に入力を作る
#   experiments/aligned/run_nodes.sh                   # SEEDS / ROUTERS / CASES / JOBS で変更可
# 既存の設定ファイルは変更しない。共通設定は common.txt、人の動きは mv_<場面>.txt を使い、実行ごとに上書きする。
cd "$(dirname "$0")/../.."
export SEEDS="${SEEDS:-1 2 3}"
export TAG="${TAG:-aligned_nodes}"
ROUTERS="${ROUTERS:-E_ProphetRouter ProphetV2Router ProphetRouterFuzzy}"
CASES="${CASES:-festival:20 festival:40 festival:80 festival:150 sanga:800}"
JOBS="${JOBS:-4}"
export BUILD=experiments/.build_aligned
IN=experiments/aligned/inputs_full
run_one() {
  case_="$1"; r="$2"; s="$3"; sc="${case_%%:*}"; N="${case_##*:}"
  OUT="experiments/results/$TAG/${sc}_n$N/$r/seed$s"; NAME="${TAG}_${sc}_n${N}_${r}_seed$s"
  if grep -q '^created:' "$OUT/${NAME}_MessageStatsReport.txt" 2>/dev/null; then echo "skip $NAME (done)"; return 0; fi
  mkdir -p "$OUT"
  {
    echo "Group.router = $r"
    echo "MovementModel.rngSeed = $s"
    echo "Scenario.name = $NAME"
    echo "Report.reportDir = $OUT/"
    echo "Group1.nrofHosts = $N"
    echo "Events1.filePath = experiments/aligned/inputs_full/events_${sc}_n${N}_seed$s.txt"
    if [ "$sc" = festival ]; then echo "Scenario.endTime = 32400"; else
      echo "ExternalMovement.file = crowd/out/sanga_trace_seed$s.txt"
      python3 -c "import json;w=json.load(open('crowd/out/sanga_meta_seed$s.json'))['world_size'];print(f'MovementModel.worldSize = {int(w[0])}, {int(w[1])}')"
    fi
  } > "$OUT/override.txt"
  start=$(date +%s); echo "start $NAME"
  java -Xmx3g -XX:+UseSerialGC -Djava.util.Arrays.useLegacyMergeSort=true -cp "$BUILD:lib/*" core.DTNSim -b 1 \
    experiments/aligned/common.txt experiments/aligned/mv_$sc.txt "$OUT/override.txt" > "$OUT/run.log" 2>&1
  CODE=$?
  if [ "$CODE" -ne 0 ] || grep -q "SimError\|Exception\|Can't start" "$OUT/run.log"; then
    for f in "$OUT/${NAME}"_*Report.txt; do [ -f "$f" ] && mv "$f" "$f.incomplete"; done
    echo "FAILED $NAME (exit $CODE) -> $OUT/run.log"; return 1
  fi
  echo "end   $NAME $(( $(date +%s) - start ))秒"
}
export -f run_one
JOBLIST=$(for c in $CASES; do for r in $ROUTERS; do for s in $SEEDS; do echo "$c $r $s"; done; done; done)
RUN="xargs -P $JOBS -L 1 bash -c 'run_one \$0 \$1 \$2'"
if command -v caffeinate >/dev/null 2>&1; then echo "$JOBLIST" | caffeinate -i bash -c "$RUN"
else echo "$JOBLIST" | bash -c "$RUN"; fi
