#!/bin/bash
# 神山祭1日シミュレーション(500人)を、3手法 x シードでまとめて回す。完了済みはスキップ。
#   DRYRUN=1 experiments/run_festival.sh
#   SEEDS="1" JOBS=4 nohup experiments/run_festival.sh > experiments/festival.log 2>&1 &
# 環境変数: ROUTERS / SEEDS(既定 "1") / JOBS(既定 4) / TAG / EXTRA / REBUILD=1(再コンパイル)
# ※ 新しい移動モデルを含むので、専用のビルド先 experiments/.build_festival を使う(.build は触らない)
cd "$(dirname "$0")/.."
ROUTERS="${ROUTERS:-ProphetRouterFuzzy ProphetV2Router E_ProphetRouter}"
SEEDS="${SEEDS:-1}"
JOBS="${JOBS:-4}"

if [ ! -d experiments/.build_festival/core ] || [ -n "${REBUILD:-}" ]; then
  echo "compiling src -> experiments/.build_festival"
  mkdir -p experiments/.build_festival
  find src -name "*.java" > experiments/.build_festival/sources.txt
  javac -nowarn -encoding UTF-8 -cp "lib/*" -d experiments/.build_festival @experiments/.build_festival/sources.txt 2>&1 | grep -v "^ノート\|^Note:"
fi

JOBLIST=$(for r in $ROUTERS; do for s in $SEEDS; do echo "$r $s"; done; done)
echo "jobs: $(echo "$JOBLIST" | wc -l | tr -d ' ')  (routers: $ROUTERS / seeds: $SEEDS / parallel: $JOBS)"
if [ -n "${DRYRUN:-}" ]; then echo "$JOBLIST"; exit 0; fi

RUN="xargs -P $JOBS -L 1 bash -c 'experiments/run_festival_one.sh \$0 \$1'"
if command -v caffeinate >/dev/null 2>&1; then
  echo "$JOBLIST" | caffeinate -i bash -c "$RUN"
else
  echo "$JOBLIST" | bash -c "$RUN"
fi
