#!/bin/bash
# 災害避難シナリオ用: 京都産業大学(避難所)の周辺のOSM生データをタイル分割で取得する。
# Overpass が混むことがあるので、公式API (api/0.6/map) を使う。1リクエスト 50000ノードまでなので 3x3 に分割。
# 範囲 (west,south,east,north) = 135.7440,35.0610,135.7700,35.0810 (約2.4km x 2.2km)
# ライセンス: (c) OpenStreetMap contributors, ODbL 1.0
cd "$(dirname "$0")"
W=135.7440; S=35.0610; E=135.7700; N=35.0810
NX=3; NY=3
mkdir -p osm_evac_tiles
for ix in $(seq 0 $((NX-1))); do for iy in $(seq 0 $((NY-1))); do
  w=$(python3 -c "print(round($W+($E-$W)*$ix/$NX,5))"); e=$(python3 -c "print(round($W+($E-$W)*($ix+1)/$NX,5))")
  s=$(python3 -c "print(round($S+($N-$S)*$iy/$NY,5))"); n=$(python3 -c "print(round($S+($N-$S)*($iy+1)/$NY,5))")
  f=osm_evac_tiles/t${ix}_${iy}.osm
  [ -s $f ] && grep -q "</osm>" $f && continue
  for try in 1 2 3; do
    curl -s -m 90 -A "academic-dtn-research" -o $f.tmp "https://api.openstreetmap.org/api/0.6/map?bbox=$w,$s,$e,$n"
    if grep -q "</osm>" $f.tmp 2>/dev/null; then mv $f.tmp $f; echo "ok tile $ix,$iy ($(wc -c <$f) bytes)"; break; fi
    echo "fail tile $ix,$iy try $try: $(head -c 120 $f.tmp | tr '\n' ' ')"; sleep $((try*5))
  done
done; done
