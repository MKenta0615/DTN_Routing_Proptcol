#!/bin/bash
# 考察1の検証: バッファだけを 5MB -> 60MB (有効期限内の約180通が全部入る大きさ) に変えて V2 と E-Prophet を実行する。
# 既存の設定ファイルは変更しない。先に aligned/run.sh を実行しておく (各実行の override.txt を使う)。
# 使い方: experiments/aligned/analysis/run_buffer60.sh   (1本で最大30分ほど、3本ずつ並列)
cd "$(dirname "$0")/../../.." || exit 1
one(){ O=experiments/results/aligned_buffer60/$1/$2/seed$3; mkdir -p "$O"
 sed "s#^Report.reportDir.*#Report.reportDir = $O/#" experiments/results/aligned_full/$1/$2/seed$3/override.txt > "$O/override.txt"
 echo "Group.bufferSize = 60M" >> "$O/override.txt"
 java -Xmx2g -XX:+UseSerialGC -Djava.util.Arrays.useLegacyMergeSort=true -cp "experiments/.build_aligned:lib/*" core.DTNSim -b 1 experiments/aligned/common.txt experiments/aligned/mv_$1.txt "$O/override.txt" > "$O/run.log" 2>&1 || echo "FAILED $*"
 rm -f "$O"/*Connectivity*; echo "$* $(grep -h '^delivery_prob' "$O"/*MessageStats*)"; }
export -f one
for s in 1 2 3; do for sc in sanga evac festival; do for r in ProphetV2Router E_ProphetRouter; do echo $sc $r $s; done; done; done | xargs -P 3 -L 1 bash -c 'one $0 $1 $2'
