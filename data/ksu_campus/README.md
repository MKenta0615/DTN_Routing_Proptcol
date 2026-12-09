# data/ksu_campus — 京都産業大学キャンパス WKT地図（OSM抽出）

The ONEシミュレータのHelsinki地図（`data/Helsinki/*.wkt`）と同じ構造・形式で、
京都産業大学 神山キャンパスの道路・歩道ネットワークをOpenStreetMap (OSM) から
実際に抽出し、シミュレータの `MapBasedMovement` / `WKTMapReader` でそのまま
読み込める座標系に変換したものです。

## ソースデータ

- 取得元: OpenStreetMap 公式API `GET /api/0.6/map`
  (`https://www.openstreetmap.org/api/0.6/map?bbox=135.7530,35.0675,135.7625,35.0760`)
- 範囲(bbox, west,south,east,north): `135.7530, 35.0675, 135.7625, 35.0760`
  （号館・神山ホール・万有館・サギタリウス館・中央図書館・体育館などキャンパス中核部を包含）
- 生データ: `ksu_osm_raw.json`（このbboxで取得したhighway=*の道・歩道255本、
  building/amenity=universityの建物35棟。再現性のため同梱）
- ライセンス: © OpenStreetMap contributors, [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)
  （このデータを配布・公開する場合は上記クレジット表記が必要です）

## 座標変換（投影）

`convert_to_wkt.py` が生データを以下の方法でシミュレータ用ローカル座標(メートル)に変換しています。

1. 局所正距円筒図法（equirectangular, tangent-plane）で経緯度→メートルに変換。
   bboxの平均緯度(35.07175°)における1度あたりの実距離
   （経度 91208.38 m/度、緯度 110941.87 m/度）を用いた近似で、
   1km四方程度のスケールでは誤差は無視できるレベルです。
2. 原点はbboxの南西角 (135.7530, 35.0675)。
3. bboxをまたぐ道（境界近くのウェイ）を欠けさせないためOSM APIはway全体を返すので、
   実際の座標はbboxよりわずかに広がります。そこで全座標が正の値になるよう
   オフセット(`shift_m` = [232.96, 299.03]、`conversion_summary.json`参照)を
   さらに加え、原点近くの余白25mを確保しています。

> **既存の `data/ksu/*.wkt` との違い**: 既存ファイルはHelsinki地図の生座標
> （x≈2,550,000 / y≈6,670,000、フィンランドの座標系をそのまま流用）を使っており、
> 初期の設定の `MovementModel.worldSize = 2000, 2000` とは
> 桁違いに大きく、実際にはロードできない状態でした。本フォルダの座標は
> 0〜1650×1700m程度に正規化済みで、worldSizeと整合しています。

## ファイル一覧

| ファイル | 内容 | 件数 |
|---|---|---|
| `main_roads.wkt` | 幹線道路 (`highway=primary/tertiary/unclassified`) | 3 |
| `roads.wkt` | 一般道路・構内車道 (`residential/service/track`) | 45 |
| `pedestrian_paths.wkt` | 歩道・階段等 (`footway/path/pedestrian/steps/cycleway`) | 196 |
| `buildings_poi.wkt` | 号館・施設の代表点（POINT、建物ポリゴンの重心） | 35 |
| `buildings_index.json` / `.csv` | 各建物名とその座標(x,y および元の緯度経度)の対応表 | 35 |
| `ksu_osm_raw.json` | 変換前の生OSMデータ（再現性・監査用） | — |
| `convert_to_wkt.py` | 変換スクリプト本体（再実行・bbox変更などに利用可） | — |
| `conversion_summary.json` | 変換パラメータ・座標範囲・推奨worldSize・接続性フィルタのサマリ | — |
| `excluded_ways.json` | 接続性フィルタで除外した10本のwayの詳細（下記参照） | 10 |

道路・歩道の総延長: 幹線 約1.68km、一般道路 約6.0km、歩道 約8.5km。

`bus_stop` タグの1件（ノード5個のway）はルート網として意味を持たないため変換対象外にしています。

## 接続性フィルタ（重要・シミュレータ起動エラーの原因と対策）

The ONEの `MapBasedMovement.checkMapConnectedness()` は、`mapFile1〜3`
（`main_roads.wkt` + `roads.wkt` + `pedestrian_paths.wkt`）を1つに結合した
グラフ**全体**が単一の連結成分であることを無条件に要求します（`Settings`の
`MovementModel.ignoreMapConnectivity` のようなキーは**実在しません**。設定
ファイルに書いても何の効果もない死んだキーなので注意してください）。
条件を満たさない場合、シミュレータは起動時に以下のような
`SettingsError` で即座に停止します。

```
SimMap is not fully connected. Only 328 out of 1541 map nodes can be
reached from Nt4@(1097.61,489.85). E.g. Nt8@(788.41,534.22) can't be reached
```

OSMから抽出した生データ（255way・1541ノード）を実際にグラフ化して調べたところ、
主要キャンパスネットワーク（1208ノード）から切り離された孤立した断片が
2つ存在していました。

| 断片 | ノード数 | 本線からの最短距離 | 内容 |
|---|---|---|---|
| 断片A | 328 | 約73.2m | `track`×8 + `footway`×1（way id: 128515362, 128515412, 128515592, 128515653, 128515792, 1148278475, 1148278476, 1148278479, 1148278480）。キャンパス北東側(x:950〜1580, y:240〜1000付近)に位置し、舗装された学内動線とはつながっていない山道・作業道と見られます |
| 断片B | 5 | 約18.9m | `steps`×1（way id: 242496473）。x:405〜413, y:955〜1028付近の孤立した階段 |

これらは神山祭の来場者・スタッフの歩行動線としては使われない（＝主要な
歩道・道路ネットワークに接続していない）と判断し、`main_roads.wkt` /
`roads.wkt` / `pedestrian_paths.wkt` から**除外**しました。除外後、
残り244way・1208ノードのグラフは単一連結成分であることをBFSで確認済みです
（`analyze_connectivity.py` 相当のロジックで検証）。

除外したwayの詳細（id・座標・種別）は `excluded_ways.json` を参照してください。
現状の学内動線的に問題ないはずですが、もし断片Aが実際に神山祭で使う経路
（例: 屋外音楽練習エリアへの通路など）であれば、本線との間に歩道を1本
（架空の接続エッジではなく実際の抽出漏れがないか）OSM側で確認のうえ、
`convert_to_wkt.py` を再実行してください。

## POIスナップ（重要・2つ目の起動エラーの原因と対策）

接続性の修正後、`No MapNode in SimMap at location (x,y) (after translation)
from file data/ksu_campus/poi_kamiyama_hall.wkt` というエラーが発生しました。
これは `movement.map.PointsOfInterest.readPoisOf()` の仕様で、POIファイルの
座標は道路・歩道ネットワークの**実際のノード座標と1ビットも違わず完全一致**
している必要があるためです（`SimMap.getNodeByCoord()` はハッシュ照合で、
「近い」だけでは一致しません）。従来のPOI座標は建物ポリゴンの重心
（OSM上の建物の中心点）であり、ネットワークの頂点そのものではなかったため
失敗していました。

対策として、各POIを最寄りの実ネットワーク頂点（フィルタ後の
main_roads/roads/pedestrian_paths に実在する頂点）へスナップし直しました。
座標は `poi_snap_report.json` に、元座標・スナップ後座標・スナップ距離を
記録しています。

| POI | 元座標(建物重心) | スナップ後座標(実ノード) | スナップ距離 |
|---|---|---|---|
| 神山ホール | (574.99, 689.55) | (588.673, 691.764) | 13.86 m |
| 壱馬力 | (618.77, 561.96) | (616.035, 560.853) | 2.95 m |
| 万有館 | (709.98, 700.64) | (707.244, 712.843) | 12.51 m |
| 三叉路 | (643.40, 687.33) | (643.398, 687.327) | 0.00 m（ほぼ同一） |
| サギタリウス館 | (726.40, 567.51) | (726.397, 546.430) | 21.08 m |
| 12号館 | (708.16, 526.46) | (698.123, 534.227) | 12.69 m |

The ONE本体のクラス（`input.WKTMapReader` + `movement.map.SimMap` の
mirror/translate + `movement.map.PointsOfInterest` と全く同じ変換ロジック）を
使って実際に検証し、6件すべてが実ノードに厳密一致することを確認済みです。
そのため `Group.nodeLocation`（模擬店Group4〜9のStationaryMovement）は
マップグラフに縛られないので変更不要です（この一致制約が働くのは
`PointsOfInterest.poiFileN` 経由でShortestPathMapBasedMovementの目的地に
使う場合のみです）。

## 推奨 worldSize

```
MovementModel.worldSize = 1650, 1700
```

（実データの座標範囲は x: 25.0–1580.1, y: 25.0–1638.1。左右上下に25m前後の余白込み）

## 設定ファイルへの反映例

このフォルダの地図は、ルート直下の `default_settings_Koyamafes_festival.txt`(神山祭1日版)が使っています。
`worldSize = 1650, 1700`、道路・歩道の3ファイル、`poi_*.wkt` の6つを読み込みます。
最小構成だけ知りたい場合は例えば以下のように書きます。

```
MovementModel.worldSize = 1650, 1700

MapBasedMovement.nrofMapFiles = 3
MapBasedMovement.mapFile1 = data/ksu_campus/main_roads.wkt
MapBasedMovement.mapFile2 = data/ksu_campus/roads.wkt
MapBasedMovement.mapFile3 = data/ksu_campus/pedestrian_paths.wkt

PointsOfInterest.nrofPoiFiles = 1
PointsOfInterest.poiFile1 = data/ksu_campus/buildings_poi.wkt
```

模擬店6エリア分の個別POIファイル `poi_*.wkt`（1点だけのWKTファイル）は以下の6つです。

| ファイル | エリア | x (m) | y (m) | 備考 |
|---|---|---|---|---|
| `poi_kamiyama_hall.wkt` | 神山ホール | 588.673 | 691.764 | 建物重心から最寄りネットワーク頂点へスナップ済み(13.86m) |
| `poi_ichibariki.wkt` | 壱馬力 | 616.035 | 560.853 | 同上(2.95m)。元は`data/ksu_real/ksu_ichibariki.wkt`の旧抽出点を再投影 |
| `poi_banyukan.wkt` | 万有館 | 707.244 | 712.843 | 同上(12.51m) |
| `poi_sansaro.wkt` | 三叉路 | 643.398 | 687.327 | 同上(0.00m、ほぼ誤差なし) |
| `poi_sagittarius.wkt` | サギタリウス館 | 726.397 | 546.430 | 同上(21.08m) |
| `poi_bldg12.wkt` | 12号館 | 698.123 | 534.227 | 同上(12.69m) |

上記は建物の実際の位置そのものではなく、「POIスナップ」セクションで説明した
理由により最寄りの道路・歩道ネットワーク頂点に強制的に一致させた座標です。
「壱馬力」「三叉路」はOSM上に同名の建物・地物が見当たらなかったため、既存プロジェクトの
`data/ksu_real/ksu_ichibariki.wkt` / `ksu_sansaro.wkt` にあった手動抽出座標（緯度経度）を
本フォルダと同じ投影式で新しい座標系に変換したうえでスナップしています。

模擬店のグループは `MapBasedMovement.okMaps` ではなく `StationaryMovement` +
`GroupN.nodeLocation = x, y` で位置を固定しています（座標は設定ファイル側の値で、上記POIの座標とは別です）。

## 主な建物とキャンパス内座標（抜粋）

`buildings_index.json` / `.csv` に全35件を記載。代表例（座標はOSM建物ポリゴンの重心）:

| 建物名 | x (m) | y (m) |
|---|---|---|
| 神山ホール | 575.2 | 689.4 |
| 万有館 | 710.3 | 701.1 |
| サギタリウス館 | 726.2 | 567.8 |
| 12号館 | 708.2 | 526.1 |
| 中央図書館 | — | — （json/csv参照） |
| 総合体育館 | — | — （json/csv参照） |

## 再現・再取得方法

`convert_to_wkt.py` 冒頭の `BBOX` 定数を変更し、同じ手順で
`https://www.openstreetmap.org/api/0.6/map?bbox=...` から取得し直せば、
範囲を広げる／狭める、道路種別の振り分けを変えるなどの再生成が可能です。
