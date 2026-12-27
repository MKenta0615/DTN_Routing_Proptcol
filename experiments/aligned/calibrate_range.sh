#!/bin/bash
# 通信範囲を変えて「新しい接触の回数」だけを測る (メッセージなし・シード1・最初の4.5時間)。
# 接触の数は手法によらず同じなので、手法は1つで足りる。既存の設定は変更しない。
#   experiments/aligned/calibrate_range.sh                 # 範囲の候補は RANGES_<sc> で変更可
#   python3 experiments/aligned/calibrate_range.py         # 集計
cd "$(dirname "$0")/../.."
BUILD=experiments/.build_aligned
IN=experiments/aligned/inputs_full
JOBS="${JOBS:-4}"
export BUILD IN
RANGES_sanga="${RANGES_sanga:-10 20 40 80 160}"
RANGES_evac="${RANGES_evac:-10 20 40 80 160}"
RANGES_festival="${RANGES_festival:-1 2 3 5 10}"
run_one() {
  sc="$1"; R="$2"
  OUT="experiments/results/range_calib/$sc/r$R"; NAME="calib_${sc}_r$R"
  if ls "$OUT"/*_ConnectivityONEReport.txt >/dev/null 2>&1 && grep -q done "$OUT/status" 2>/dev/null; then echo "skip $NAME"; return 0; fi
  mkdir -p "$OUT"
  {
    echo "Group.router = E_ProphetRouter"
    echo "MovementModel.rngSeed = 1"
    echo "Scenario.name = $NAME"
    echo "Report.reportDir = $OUT/"
    echo "Scenario.endTime = 16080"
    echo "btInterface.transmitRange = $R"
    echo "Events.nrof = 0"
    echo "Report.nrofReports = 1"
    echo "Report.report1 = ConnectivityONEReport"
    [ "$sc" != festival ] && echo "ExternalMovement.file = $IN/trace_${sc}_seed1.txt"
    [ "$sc" != festival ] && python3 -c "import json;w=json.load(open('crowd/out/${sc}_meta_seed1.json'))['world_size'];print(f'MovementModel.worldSize = {int(w[0])}, {int(w[1])}')"
  } > "$OUT/override.txt"
  start=$(date +%s); echo "start $NAME"
  java -Xmx2g -XX:+UseSerialGC -Djava.util.Arrays.useLegacyMergeSort=true -cp "$BUILD:lib/*" core.DTNSim -b 1 \
    experiments/aligned/common.txt experiments/aligned/mv_$sc.txt "$OUT/override.txt" > "$OUT/run.log" 2>&1
  if [ $? -ne 0 ] || grep -q "SimError\|Exception\|Can't start" "$OUT/run.log"; then echo "FAILED $NAME -> $OUT/run.log"; return 1; fi
  echo done > "$OUT/status"; echo "end   $NAME $(( $(date +%s) - start ))秒"
}
export -f run_one
JOBLIST=$(for sc in sanga evac festival; do v="RANGES_$sc"; for R in ${!v}; do echo "$sc $R"; done; done)
echo "$JOBLIST" | xargs -P "$JOBS" -L 1 bash -c 'run_one $0 $1'
