#!/bin/bash
# 災害避難シナリオ: 3手法 x シード を回す。
#   1) シードごとに群集シミュレーション(軌跡 + 情報共有イベント)を生成  (crowd/evac_crowd.py)
#   2) 手法 x シードごとに ONE を実行
# 途中で止めても、完了済みの軌跡・実行は再実行時にスキップされる。
#
#   DRYRUN=1 experiments/run_evac.sh                         # 実行せずジョブ一覧だけ表示
#   SEEDS="1 2 3" JOBS=3 experiments/run_evac.sh             # 本番
#   EVACUEES=2000 APP_RATIO=0.15 SEEDS="1" experiments/run_evac.sh
#   ROUTERS="E_ProphetRouter" SEEDS="1" experiments/run_evac.sh    # 一部だけ
#   EXTRA=<追加の設定ファイル> TAG=evac_lowbat experiments/run_evac.sh   # 設定を一部だけ変えた感度分析
#     (例: 追加の設定ファイルに「Group.initialEnergy = 1000, 3500」と書けば、発災時の電池が少ない場合を試せる)
#
# 環境変数: SEEDS(既定 "1 2 3") / ROUTERS / JOBS(ONEの並列数, 既定 3) / GEN_JOBS(軌跡生成の並列数, 既定 2)
#          EVACUEES(避難者数, 既定 2000) / APP_RATIO(ONEノードにする割合, 既定 0.15)
#          R_FANOUT(R: 経路・避難所の様子の宛先数, 既定 3) / S_FANOUT(S: 安否・情報共有の宛先数, 既定 2)
#          EXTRA(追加の設定ファイル。基本設定の後・実行ごとの上書きの前に読む) / TAG(結果フォルダ名。既定 evac)
# 軌跡は crowd/out/evac_trace_seed<k>.txt。結果は experiments/results/<TAG>/<router>/seed<k>/
cd "$(dirname "$0")/.."

SETTINGS="${SETTINGS:-default_settings_Evac.txt}"
SEEDS="${SEEDS:-1 2 3}"
ROUTERS="${ROUTERS:-ProphetRouterFuzzy ProphetV2Router E_ProphetRouter}"
JOBS="${JOBS:-3}"
GEN_JOBS="${GEN_JOBS:-2}"
EVACUEES="${EVACUEES:-2000}"
APP_RATIO="${APP_RATIO:-0.15}"
R_FANOUT="${R_FANOUT:-3}"
S_FANOUT="${S_FANOUT:-2}"
TAG="${TAG:-evac}"
EXTRA="${EXTRA:-}"
export SETTINGS EVACUEES APP_RATIO R_FANOUT S_FANOUT TAG EXTRA

echo "seeds: $SEEDS / routers: $ROUTERS / 避難者 $EVACUEES人 x 普及率 $APP_RATIO / R宛先 $R_FANOUT人 S宛先 $S_FANOUT人 / tag: $TAG"
if [ -n "${DRYRUN:-}" ]; then
  for s in $SEEDS; do echo "gen  seed=$s"; for r in $ROUTERS; do echo "run  $r seed=$s"; done; done
  exit 0
fi

if [ ! -x crowd/.venv/bin/python ]; then
  echo "crowd/.venv がありません。先に: python3 -m venv crowd/.venv && crowd/.venv/bin/pip install jupedsim shapely numpy matplotlib"
  exit 1
fi
if [ ! -d crowd/data/osm_evac_tiles ]; then
  echo "OSMデータがありません。先に: crowd/data/fetch_osm_evac.sh"
  exit 1
fi
if [ ! -d experiments/.build/core ] || [ -n "${REBUILD:-}" ]; then
  echo "compiling src -> experiments/.build"
  mkdir -p experiments/.build
  find src -name "*.java" > experiments/.build/sources.txt
  javac -nowarn -encoding UTF-8 -cp "lib/*" -d experiments/.build @experiments/.build/sources.txt 2>&1 | grep -v "^ノート\|^Note:"
fi

# ---- 1) 軌跡の生成 (シードごとに1回。出力があればスキップ。人数や普及率を変えたら crowd/out/evac_*_seed<k>.* を消す)
gen_one() {
  s="$1"
  if [ -f "crowd/out/evac_meta_seed$s.json" ]; then echo "skip gen seed=$s (done)"; return 0; fi
  echo "gen  seed=$s"
  (cd crowd && .venv/bin/python -u evac_crowd.py --evacuees "$EVACUEES" --app-ratio "$APP_RATIO" \
      --r-fanout "$R_FANOUT" --s-fanout "$S_FANOUT" --seed "$s") > "crowd/out/gen_evac_seed$s.log" 2>&1 \
    || { echo "FAILED gen seed=$s (crowd/out/gen_evac_seed$s.log)"; return 1; }
  # メタが最後に書かれるので、あれば成功
  [ -f "crowd/out/evac_meta_seed$s.json" ]
}
export -f gen_one
mkdir -p crowd/out
echo $SEEDS | tr ' ' '\n' | xargs -P "$GEN_JOBS" -I{} bash -c 'gen_one {}' || exit 1

# ---- 2) ONE の実行
run_one() {
  r="$1"; s="$2"
  NAME="${TAG}_${r}_seed${s}"
  OUT="experiments/results/$TAG/$r/seed$s"
  META="crowd/out/evac_meta_seed$s.json"
  MS="$OUT/${NAME}_MessageStatsReport.txt"
  END=$(python3 -c "import json;print(int(json.load(open('$META'))['end_time']))")
  if [ -f "$MS" ] && grep -q '^created:' "$MS"; then
    ST=$(awk '/^sim_time:/{print int($2)}' "$MS")
    if [ "${ST:-0}" -ge "$((END - 1))" ]; then echo "skip $NAME (done)"; return 0; fi
  fi
  mkdir -p "$OUT"
  python3 - "$META" "$r" "$s" "$NAME" "$OUT" > "$OUT/override.txt" <<'PY'
import json, sys
m = json.load(open(sys.argv[1])); r, s, name, out = sys.argv[2:6]
print(f"Group.router = {r}")
print(f"MovementModel.rngSeed = {s}")
print(f"Scenario.name = {name}")
print(f"Scenario.endTime = {int(m['end_time'])}")
print(f"Report.reportDir = {out}/")
print(f"Group1.nrofHosts = {m['n_one_nodes']}")
print(f"MovementModel.worldSize = {int(m['world_size'][0])}, {int(m['world_size'][1])}")
print(f"ExternalMovement.file = crowd/out/evac_trace_seed{s}.txt")
print(f"Events1.filePath = crowd/out/evac_events_seed{s}.txt")
PY
  echo "start $NAME"
  # useLegacyMergeSort: ProphetV2Router のソートが "Comparison method violates its general contract" で落ちるのを避ける
  java -Xmx2g -XX:+UseSerialGC -Djava.util.Arrays.useLegacyMergeSort=true -cp "experiments/.build:lib/*" \
      core.DTNSim -b 1 "$SETTINGS" ${EXTRA:+"$EXTRA"} "$OUT/override.txt" > "$OUT/run.log" 2>&1
  CODE=$?
  if [ "$CODE" -ne 0 ] || grep -q "SimError\|Exception\|Can't start" "$OUT/run.log"; then
    for f in "$OUT/${NAME}"_*Report.txt; do [ -f "$f" ] && mv "$f" "$f.incomplete"; done
    echo "FAILED $NAME (exit $CODE) -> $OUT/run.log"; return 1
  fi
  echo "end   $NAME"
}
export -f run_one

JOBLIST=$(for r in $ROUTERS; do for s in $SEEDS; do echo "$r $s"; done; done)
RUN="xargs -P $JOBS -L 1 bash -c 'run_one \$0 \$1'"
if command -v caffeinate >/dev/null 2>&1; then
  echo "$JOBLIST" | caffeinate -i bash -c "$RUN"
else
  echo "$JOBLIST" | bash -c "$RUN"
fi
