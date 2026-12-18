#!/bin/bash
# 条件をそろえた比較実験: 3行動パターン x 3手法 x シード。完了済みはスキップする。
#   python3 experiments/aligned/make_inputs.py 1   # 先に入力を作る
#   experiments/aligned/run.sh                     # SEEDS / ROUTERS / SCENARIOS / JOBS / END_TIME / TAG で変更可
cd "$(dirname "$0")/../.."
export SEEDS="${SEEDS:-1}"
export TAG="${TAG:-aligned}"
ROUTERS="${ROUTERS:-E_ProphetRouter ProphetV2Router ProphetRouterFuzzy}"
SCENARIOS="${SCENARIOS:-sanga evac festival}"
JOBS="${JOBS:-4}"
export BUILD=experiments/.build_aligned
# MODE=full: 各シナリオ本来の長さ (先に make_inputs.py <seed> full)
export MODE="${MODE:-}"
if [ ! -d $BUILD/core ] || [ -n "${REBUILD:-}" ]; then
  echo "compiling src -> $BUILD"
  mkdir -p $BUILD
  find src -name "*.java" > $BUILD/sources.txt
  javac -nowarn -encoding UTF-8 -cp "lib/*" -d $BUILD @$BUILD/sources.txt || exit 1
fi
run_one() {
  sc="$1"; r="$2"; s="$3"
  OUT="experiments/results/$TAG/$sc/$r/seed$s"; NAME="${TAG}_${sc}_${r}_seed$s"
  if grep -q '^created:' "$OUT/${NAME}_MessageStatsReport.txt" 2>/dev/null; then echo "skip $NAME (done)"; return 0; fi
  mkdir -p "$OUT"
  IN=experiments/aligned/inputs; END="${END_TIME:-}"
  if [ "$MODE" = full ]; then
    IN=experiments/aligned/inputs_full
    case $sc in evac) END="${END:-21600}";; festival) END="${END:-32400}";; esac
  fi
  {
    echo "Group.router = $r"
    echo "MovementModel.rngSeed = $s"
    echo "Scenario.name = $NAME"
    echo "Report.reportDir = $OUT/"
    [ -n "$END" ] && echo "Scenario.endTime = $END"
    [ "$sc" != festival ] && echo "ExternalMovement.file = $IN/trace_${sc}_seed$s.txt"
    echo "Events1.filePath = $IN/events_${sc}_seed$s.txt"
    [ "$sc" != festival ] && python3 -c "import json;w=json.load(open('crowd/out/${sc}_meta_seed$s.json'))['world_size'];print(f'MovementModel.worldSize = {int(w[0])}, {int(w[1])}')"
  } > "$OUT/override.txt"
  start=$(date +%s); echo "start $NAME"
  java -Xmx2g -XX:+UseSerialGC -Djava.util.Arrays.useLegacyMergeSort=true -cp "$BUILD:lib/*" core.DTNSim -b 1 \
    experiments/aligned/common.txt experiments/aligned/mv_$sc.txt "$OUT/override.txt" > "$OUT/run.log" 2>&1
  CODE=$?
  if [ "$CODE" -ne 0 ] || grep -q "SimError\|Exception\|Can't start" "$OUT/run.log"; then
    for f in "$OUT/${NAME}"_*Report.txt; do [ -f "$f" ] && mv "$f" "$f.incomplete"; done
    echo "FAILED $NAME (exit $CODE) -> $OUT/run.log"; return 1
  fi
  echo "end   $NAME $(( $(date +%s) - start ))秒"
}
export -f run_one
JOBLIST=$(for sc in $SCENARIOS; do for r in $ROUTERS; do for s in $SEEDS; do echo "$sc $r $s"; done; done; done)
RUN="xargs -P $JOBS -L 1 bash -c 'run_one \$0 \$1 \$2'"
if command -v caffeinate >/dev/null 2>&1; then echo "$JOBLIST" | caffeinate -i bash -c "$RUN"
else echo "$JOBLIST" | bash -c "$RUN"; fi
