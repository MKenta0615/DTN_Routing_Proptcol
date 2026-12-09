# DTN ルーティング比較: PRoPHET v2 / E-PRoPHET / ファジィ PRoPHET

シミュレータ [The ONE](https://akeranen.github.io/the-one/) v1.5.1 を使い、3つの手法を3つのシナリオで比べた実験一式です。
(元の ONE の README は `README_ONE.md`)

| 手法 | クラス (`src/routing/`) |
|---|---|
| PRoPHET v2 | `ProphetV2Router` |
| E-PRoPHET (電池・空きバッファを考慮) | `E_ProphetRouter` |
| ファジィ PRoPHET | `ProphetRouterFuzzy` |

| シナリオ | 設定ファイル | 結果 (`experiments/results/`) |
|---|---|---|
| 災害時の避難 (京産大総合体育館, 避難者2000人) | `default_settings_Evac.txt` | `evac/`, `evac_noack/` (ACKなしのE-PRoPHET), `evac_cmp/` (比較表・図) |
| 京都サンガスタジアム (8000人) | `default_settings_Sanga.txt` | `sanga/` |
| 神山祭 (500人, 9時間) | `default_settings_Koyamafes_festival.txt` + `experiments/festival/*.txt` | `festival_scaled/` (発表で使用), `festival/` (電池設定を変える前の旧結果) |

どのシナリオも現時点ではシード1の結果のみです。

## 元のリポジトリとの関係

- ベース: The ONE v1.5.1 と、E-PRoPHET の元コード
  <https://github.com/SibusisoShabalala/Eenrgy-Efficient-Prophet_Routing_Protocol> (2025-12-01 に取得)。
- 取得後に変更したもの:
  - `src/routing/E_ProphetRouter.java`: 電池しきい値の設定キーの修正、空きバッファ条件の追加、
    電池の減り方による予測値の割引 (割引の式は独自実装)。変更履歴はファイル先頭のコメントにあります。
  - `src/routing/ProphetV2Router.java`
  - `src/gui/DTNSimGUI.java`: DTN2 連携 (`DTN2Manager`) の呼び出しをコメントアウト。
    あわせて DTN2 連携 (`DTN2Manager.java`, `DTN2Events.java`, `DTN2Reporter.java`)、`src/test/`、`src/lib/` は取り除いてあります。
- 取得後に追加したもの:
  - `src/routing/ProphetRouterFuzzy.java`, `ProphetRouterFuzzyDensity.java`, `Re_ProphetRouterFuzzy.java`, `fuzzyEnergy.fcl`, `fuzzyDensity.fcl`
  - `src/movement/FestivalMovement.java`, `src/report/StageCrowdReport.java` (神山祭の動き・会場の集計)
  - `crowd/` (JuPedSim による群集シミュレーション。ONE に渡す軌跡とメッセージ発信イベントを作る)
  - `experiments/` (実行・集計スクリプトと結果)
  - `data/ksu*/` (京産大キャンパスの地図データ。OpenStreetMap 由来を含む), `default_settings_*.txt`

## フォルダ構成

| 場所 | 内容 |
|---|---|
| `src/` | ONE のソース (Java) と、上記の追加・変更 |
| `lib/` | 依存 jar (`jFuzzyLogic.jar` ほか) |
| `default_settings_Evac.txt`, `_Sanga.txt`, `_Koyamafes_festival.txt` | 3シナリオの ONE 設定 (電池・バッファ・メッセージ・無線の条件を含む) |
| `crowd/` | 群集シミュレーション (`evac_crowd.py`, `sanga_crowd.py`)。`out/` に生成済みの軌跡とイベント (シード1)、`data/` に OSM 生データ。詳しくは `crowd/README.md` |
| `experiments/` | `run_*.sh` (実行), `summarize*.py` (集計), `results/` (結果) |
| `data/` | 地図データ (WKT) |
| `slides/data.json` | 発表スライドのグラフ用データ |

## 再現手順

必要なもの: Java (JDK 21 で確認), Python 3 (群集シミュレーションを作り直す場合のみ)。

```bash
# ONE のコンパイル (各 run_*.sh は experiments/.build が無ければ自動でやります)
mkdir -p experiments/.build
find src -name "*.java" > experiments/.build/sources.txt
javac -nowarn -encoding UTF-8 -cp "lib/*" -d experiments/.build @experiments/.build/sources.txt

# 1 本だけ実行する例 (災害時, E-PRoPHET, シード1)
SEEDS="1" ROUTERS="E_ProphetRouter" experiments/run_evac.sh

# 3シナリオとも
experiments/run_evac.sh       # 災害時 (crowd/.venv が必要。下記)
experiments/run_sanga.sh      # サンガ (同上)
experiments/run_festival.sh   # 神山祭

# 集計
python3 experiments/summarize_evac.py
python3 experiments/summarize_sanga.py
```

群集シミュレーション (軌跡を作り直す場合) の環境:

```bash
python3 -m venv crowd/.venv && crowd/.venv/bin/pip install -r crowd/requirements.txt
```

`run_evac.sh` と `run_sanga.sh` は、軌跡が `crowd/out/` にあっても `crowd/.venv` の有無を確認するので、先に上の環境を作ってください。
軌跡があるシードは生成をスキップします。
人数や普及率を変えるときは `crowd/out/<シナリオ>_*_seed<k>.*` を消してください。

ACKなしの E-PRoPHET は、追加設定 `experiments/extra_noack.txt` (`E_ProphetRouter.ackEnabled = false`) を `EXTRA=` で渡して実行します。

## 注意

- `ProphetV2Router` はソートで "Comparison method violates its general contract" が出ることがあるため、
  実行時は `-Djava.util.Arrays.useLegacyMergeSort=true` を付けています (`run_*.sh` は付けています)。
- 災害時・サンガの人の動きの前提 (配給の時刻、来場の時刻分布、ゲート数など) には、出典を確認できていない仮定があります。
  `crowd/README.md` の「モデル化の仮定」を参照してください。
- 地図データは (c) OpenStreetMap contributors (ODbL)。
