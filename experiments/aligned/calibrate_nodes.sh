#!/bin/bash
# ノード数を変えて「新しい接触の回数」だけを測る (メッセージなし・シード1・最初の4.5時間・範囲10m)。
#   神山祭: ノード数を減らす / サンガ: 元の800ノードの軌跡をそのまま使う。既存の設定は変更しない。
#   experiments/aligned/calibrate_nodes.sh && python3 experiments/aligned/calibrate_nodes.py
cd "$(dirname "$0")/../.."
BUILD=experiments/.build_aligned
JOBS="${JOBS:-4}"
export BUILD
NODES_festival="${NODES_festival:-10 20 40 80 150}"
run_one() {
  sc="$1"; N="$2"
  OUT="experiments/results/node_calib/${sc}_n$N"; NAME="ncalib_${sc}_n$N"
  if [ -f "$OUT/status" ]; then echo "skip $NAME"; return 0; fi
  mkdir -p "$OUT"
  {
    echo "Group.router = E_ProphetRouter"
    echo "MovementModel.rngSeed = 1"
    echo "Scenario.name = $NAME"
    echo "Report.reportDir = $OUT/"
    echo "Scenario.endTime = 16080"
    echo "Group1.nrofHosts = $N"
    echo "Events.nrof = 0"
    echo "Report.nrofReports = 1"
    echo "Report.report1 = ConnectivityONEReport"
    if [ "$sc" = sanga ]; then
      echo "ExternalMovement.file = crowd/out/sanga_trace_seed1.txt"
      echo "MovementModel.worldSize = 1049, 359"
    fi
  } > "$OUT/override.txt"
  start=$(date +%s); echo "start $NAME"
  java -Xmx3g -XX:+UseSerialGC -Djava.util.Arrays.useLegacyMergeSort=true -cp "$BUILD:lib/*" core.DTNSim -b 1 \
    experiments/aligned/common.txt experiments/aligned/mv_$sc.txt "$OUT/override.txt" > "$OUT/run.log" 2>&1
  if [ $? -ne 0 ] || grep -q "SimError\|Exception\|Can't start" "$OUT/run.log"; then echo "FAILED $NAME -> $OUT/run.log"; return 1; fi
  echo done > "$OUT/status"; echo "end   $NAME $(( $(date +%s) - start ))秒"
}
export -f run_one
JOBLIST=$( { echo "sanga 800"; for N in $NODES_festival; do echo "festival $N"; done; } )
echo "$JOBLIST" | xargs -P "$JOBS" -L 1 bash -c 'run_one $0 $1'
