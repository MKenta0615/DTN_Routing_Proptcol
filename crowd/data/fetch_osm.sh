#!/bin/bash
# サンガスタジアム周辺のOSM生データを取得する (south,west,north,east)。再現性のため生JSONを保存する。
# 公開Overpassは混雑で落ちることがあるので、ミラーを順に試し、失敗したら待って再試行する。
# ライセンス: (c) OpenStreetMap contributors, ODbL 1.0
BBOX="35.0090,135.5775,35.0215,135.5915"
cd "$(dirname "$0")"
QUERY="[out:json][timeout:90];
(
  way[\"highway\"]($BBOX);
  way[\"building\"]($BBOX);
  way[\"leisure\"~\"stadium|pitch|sports_centre\"]($BBOX);
  way[\"amenity\"~\"parking|toilets|bus_station\"]($BBOX);
  way[\"railway\"~\"platform|station\"]($BBOX);
  way[\"barrier\"~\"fence|wall|gate\"]($BBOX);
  node[\"railway\"~\"station|halt\"]($BBOX);
  node[\"amenity\"~\"toilets|restaurant|cafe|fast_food\"]($BBOX);
  node[\"entrance\"]($BBOX);
  relation[\"leisure\"=\"stadium\"]($BBOX);
);
out geom;"
for try in 1 2 3 4 5; do
  for url in https://overpass-api.de/api/interpreter https://overpass.kumi.systems/api/interpreter https://overpass.private.coffee/api/interpreter; do
    curl -s -m 120 -A "academic-dtn-research" --data-urlencode "data=$QUERY" "$url" > sanga_osm_raw.tmp
    if head -c 1 sanga_osm_raw.tmp | grep -q '{'; then mv sanga_osm_raw.tmp sanga_osm_raw.json; echo "ok: $url"; exit 0; fi
    echo "fail: $url (try $try)"
  done
  sleep $((try * 20))
done
echo "all attempts failed"; exit 1
