#!/usr/bin/env python3
"""サンガスタジアム試合日シナリオ(売店の口コミ)の結果を集計する。

  python3 experiments/summarize_sanga.py [結果ディレクトリ(既定 experiments/results/sanga)]

使うレポート (default_settings_Sanga.txt で出力):
  *_CreatedMessagesReport.txt    メッセージの作成時刻
  *_DeliveredMessagesReport.txt  到達した時刻・遅延(deliveryTime)・ホップ数
  *_MessageStatsReport.txt       全体の配送率・オーバーヘッド比など
  *_EnergyLevelReport.txt        電池残量(600秒おき)

出力:
  1. 時間帯別の 配送率 / 平均・中央値の遅延 / 時間帯内到達率 / 5分・10分以内到達率 / 作成数
  2. 全体のオーバーヘッド比・ホップ数 (ONE の MessageStatsReport。時間帯別は出せない)
  3. 遅延の分布(パーセンタイル表 + CDF図)  ※シードをまとめた分布
  4. 電池残量: 主要な時刻ごとの 平均 / 下位10% / ばらつき / 閾値未満の割合 / 電池切れの割合
  CSV: summary_by_phase.csv, summary_overall.csv, latency_percentiles.csv, summary_energy.csv, 図: latency_cdf.png
時間帯は「メッセージを作成した時刻」で決める(口コミは売店での滞在後に発信されるので、
入場時の売店 -> 入場、ハーフタイムの売店 -> ハーフタイム、に対応する)。
"時間帯内到達率" は、作成した時間帯が終わるまでに届いた割合
(例: ハーフタイムに作った口コミが、後半開始までに届いたか)。
"""
import csv
import glob
import json
import os
import re
import statistics
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "results", "sanga")

# 時間軸 [秒]: crowd/stadium_crowd.py と同じ。メタ(crowd/out/sanga_meta_seed*.json)があればそれを使う
KICKOFF, FIRST_HALF_END, SECOND_HALF_START, FULL_TIME, END = 6000, 8760, 9660, 12480, 16080
metas = sorted(glob.glob(os.path.join(HERE, "..", "crowd", "out", "sanga_meta_seed*.json")))
if metas:
    m = json.load(open(metas[0]))
    KICKOFF, FIRST_HALF_END = m["kickoff"], m["first_half_end"]
    SECOND_HALF_START, FULL_TIME, END = m["second_half_start"], m["full_time"], m["end_time"]
PHASES = [("入場(キックオフ前)", 0, KICKOFF), ("前半", KICKOFF, FIRST_HALF_END),
          ("ハーフタイム", FIRST_HALF_END, SECOND_HALF_START), ("後半", SECOND_HALF_START, FULL_TIME),
          ("退場(試合後)", FULL_TIME, END + 1), ("全体", 0, END + 1)]
SNAP_TIMES = [("キックオフ", KICKOFF), ("前半終了", FIRST_HALF_END), ("後半開始", SECOND_HALF_START),
              ("試合終了", FULL_TIME), ("終了", END)]
WITHIN = (300, 600)      # 「N秒以内に届いた」の基準 [秒]

# E-Prophet の電池閾値(設定ファイルから読む。無ければ1000)
THRESH = 1000.0
try:
    txt = open(os.path.join(HERE, "..", "default_settings_Sanga.txt"), encoding="utf-8").read()
    THRESH = float(re.search(r"^E_ProphetRouter\.battery_level_threshold\s*=\s*([\d.]+)", txt, re.M).group(1))
except Exception:
    pass


def read_table(path):
    return [ln.split() for ln in open(path) if ln.strip() and not ln.startswith("#")]


def pct(vals, q):
    vals = sorted(vals)
    if not vals:
        return float("nan")
    k = (len(vals) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


def run_stats(created_path, delivered_path):
    created = {r[1]: float(r[0]) for r in read_table(created_path)}
    delivered = {r[1]: (float(r[0]), float(r[4]), int(r[3])) for r in read_table(delivered_path)}
    out, lats = {}, {}
    for name, t0, t1 in PHASES:
        ids = [i for i, t in created.items() if t0 <= t < t1]
        n = len(ids)
        dl = [delivered[i] for i in ids if i in delivered]           # (到達時刻, 遅延, ホップ)
        lat = [d[1] for d in dl]
        frac = lambda c: c / n if n else float("nan")
        out[name] = dict(
            created=n, delivered=len(dl), prob=frac(len(dl)),
            lat_avg=statistics.mean(lat) if lat else float("nan"),
            lat_med=statistics.median(lat) if lat else float("nan"),
            hop_avg=statistics.mean(d[2] for d in dl) if dl else float("nan"),
            in_phase=frac(sum(1 for d in dl if d[0] < t1)) if name != "全体" else float("nan"),
            **{f"w{w}": frac(sum(1 for d in dl if d[1] <= w)) for w in WITHIN})
        lats[name] = lat
    return out, lats


def read_msgstats(path):
    d = {}
    for line in open(path):
        m = re.match(r"(\w+):\s+(\S+)", line)
        if m:
            try:
                d[m.group(1)] = float(m.group(2))
            except ValueError:
                pass
    return d


def read_energy(path):
    snaps, cur = {}, None
    for line in open(path):
        m = re.match(r"\[(\d+)\]", line)
        if m:
            cur = int(m.group(1))
            snaps[cur] = []
        else:
            p = line.split()
            if cur is not None and len(p) == 2:
                try:
                    snaps[cur].append(float(p[1]))
                except ValueError:
                    pass
    return snaps


def energy_stats(snaps):
    out = {}
    ts = sorted(snaps)
    for label, t in SNAP_TIMES:
        tn = min(ts, key=lambda x: abs(x - t))
        v = snaps[tn]
        if not v:
            continue
        out[label] = dict(t=tn, mean=statistics.mean(v), p10=pct(v, 0.10), min=min(v),
                          std=statistics.pstdev(v), below=sum(x < THRESH for x in v) / len(v),
                          dead=sum(x <= 0 for x in v) / len(v))
    return out


def ms(vals, nd=3):
    vals = [v for v in vals if v == v]
    if not vals:
        return "-"
    s = f"{statistics.mean(vals):.{nd}f}"
    return s + (f"±{statistics.stdev(vals):.{nd}f}" if len(vals) > 1 else "")


def table(title, rows, routers, width=22):
    print(f"\n== {title} ==")
    print(f"{'':<16}" + "".join(f"{r:>{width}}" for r in routers))
    for label, cells in rows:
        print(f"{label:<14}" + "".join(f"{c:>{width}}" for c in cells))


def main():
    runs = defaultdict(dict)       # router -> seed -> (phase stats, ... )
    pooled = defaultdict(lambda: defaultdict(list))     # router -> phase -> 遅延(全シード)
    overall, energy = defaultdict(dict), defaultdict(dict)
    for cpath in sorted(glob.glob(os.path.join(ROOT, "*", "seed*", "*_CreatedMessagesReport.txt"))):
        router = cpath.split(os.sep)[-3]
        seed = re.search(r"seed(\d+)", cpath.split(os.sep)[-2]).group(1)
        base = cpath.replace("_CreatedMessagesReport.txt", "")
        dpath, mpath, epath = base + "_DeliveredMessagesReport.txt", base + "_MessageStatsReport.txt", \
            base + "_EnergyLevelReport.txt"
        if not (os.path.exists(dpath) and os.path.exists(mpath)):
            continue
        mstat = read_msgstats(mpath)
        if "created" not in mstat or mstat.get("sim_time", 0) < END - 1:
            print(f"(skip 未完了: {router} seed{seed})")
            continue
        runs[router][seed], lats = run_stats(cpath, dpath)
        for ph, l in lats.items():
            pooled[router][ph] += l
        overall[router][seed] = mstat
        if os.path.exists(epath):
            energy[router][seed] = energy_stats(read_energy(epath))
    if not runs:
        print("完了した実行が見つかりません:", ROOT)
        return
    routers = sorted(runs)
    seeds_n = {r: len(runs[r]) for r in routers}
    print("手法ごとのシード数:", seeds_n)

    # ---- 1. 時間帯別
    for key, label, nd in [("prob", "配送率 (到達数/作成数)", 3),
                           ("in_phase", "時間帯内到達率 (作成した時間帯が終わるまでに届いた割合)", 3),
                           (f"w{WITHIN[0]}", f"{WITHIN[0] // 60}分以内到達率", 3),
                           (f"w{WITHIN[1]}", f"{WITHIN[1] // 60}分以内到達率", 3),
                           ("lat_avg", "平均遅延 [秒]", 1), ("lat_med", "遅延の中央値 [秒]", 1),
                           ("created", "作成メッセージ数", 0)]:
        table(label + "  (シード平均±標準偏差)",
              [(n, [ms([runs[r][s][n][key] for s in runs[r]], nd) for r in routers]) for n, _, _ in PHASES],
              routers)

    # ---- 2. 全体(ONEのMessageStatsReport)
    ov_keys = [("delivery_prob", "配送率", 3), ("overhead_ratio", "オーバーヘッド比", 1),
               ("latency_avg", "平均遅延[秒]", 1), ("hopcount_avg", "平均ホップ数", 2),
               ("dropped", "破棄(dropped)", 0), ("aborted", "中断(aborted)", 0)]
    table("全体 (ONE の MessageStatsReport。時間帯別は出せない)",
          [(lab, [ms([overall[r][s].get(k, float("nan")) for s in overall[r]], nd) for r in routers])
           for k, lab, nd in ov_keys], routers)

    # ---- 3. 遅延の分布
    qs = [0.10, 0.25, 0.50, 0.75, 0.90, 0.95]
    print("\n== 遅延の分布 [秒] (全シードをまとめたパーセンタイル。到達したメッセージのみ) ==")
    prow = []
    for ph in ("全体", "入場(キックオフ前)", "ハーフタイム"):
        print(f"  [{ph}]")
        print(f"  {'':<22}" + "".join(f"{'p' + str(int(q * 100)):>9}" for q in qs) + f"{'件数':>8}")
        for r in routers:
            v = pooled[r][ph]
            row = [pct(v, q) for q in qs]
            print(f"  {r:<22}" + "".join(f"{x:9.1f}" for x in row) + f"{len(v):8d}")
            prow.append([r, ph, len(v)] + row)
    with open(os.path.join(ROOT, "latency_percentiles.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["router", "phase", "n_delivered"] + [f"p{int(q * 100)}" for q in qs])
        w.writerows(prow)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axs = plt.subplots(1, 3, figsize=(15, 4.2))
        for ax, ph in zip(axs, ("全体", "入場(キックオフ前)", "ハーフタイム")):
            for r in routers:
                v = sorted(pooled[r][ph])
                if v:
                    ax.step(v, [(i + 1) / len(v) for i in range(len(v))], where="post", label=r)
            ax.set_xlabel("latency [s]"); ax.set_ylabel("CDF (of delivered)"); ax.grid(alpha=0.3)
            ax.set_title({"全体": "all", "入場(キックオフ前)": "arrival", "ハーフタイム": "halftime"}[ph])
        axs[0].legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(os.path.join(ROOT, "latency_cdf.png"), dpi=110)
        print("  図: latency_cdf.png")
    except Exception as e:
        print("  (CDF図は作れませんでした:", e, ")")

    # ---- 4. 電池
    erows = []
    if any(energy[r] for r in routers):
        print(f"\n== 電池残量 (シード平均。閾値 {THRESH:g} 未満=E-Prophet が中継をやめる水準) ==")
        for key, label, nd in [("mean", "残量の平均", 0), ("p10", "残量の下位10%", 0), ("std", "残量のばらつき(標準偏差)", 0),
                               ("below", f"閾値{THRESH:g}未満の割合", 3), ("dead", "電池切れ(0)の割合", 3)]:
            table(label, [(lab, [ms([energy[r][s][lab][key] for s in energy[r] if lab in energy[r][s]], nd)
                                 for r in routers]) for lab, _ in SNAP_TIMES], routers)
        for r in routers:
            for s in sorted(energy[r]):
                for lab, st in energy[r][s].items():
                    erows.append([r, s, lab, st["t"], st["mean"], st["p10"], st["min"], st["std"], st["below"], st["dead"]])
        with open(os.path.join(ROOT, "summary_energy.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["router", "seed", "when", "snapshot_t", "mean", "p10", "min", "std", "below_threshold", "dead"])
            w.writerows(erows)
        print("  ※会場外にいる間(入場前・退場後)も電池を消費する(ONEの仕様上、全ノードが最初から存在するため)")

    # ---- CSV
    with open(os.path.join(ROOT, "summary_by_phase.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["router", "seed", "phase", "created", "delivered", "delivery_prob", "in_phase_prob",
                    f"within_{WITHIN[0]}s", f"within_{WITHIN[1]}s", "latency_avg", "latency_med", "hopcount_avg"])
        for r in routers:
            for s in sorted(runs[r]):
                for n, _, _ in PHASES:
                    x = runs[r][s][n]
                    w.writerow([r, s, n, x["created"], x["delivered"], x["prob"], x["in_phase"],
                                x[f"w{WITHIN[0]}"], x[f"w{WITHIN[1]}"], x["lat_avg"], x["lat_med"], x["hop_avg"]])
    with open(os.path.join(ROOT, "summary_overall.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["router", "seed"] + [k for k, _, _ in ov_keys])
        for r in routers:
            for s in sorted(overall[r]):
                w.writerow([r, s] + [overall[r][s].get(k, "") for k, _, _ in ov_keys])
    print(f"\n-> {ROOT}/ (summary_by_phase.csv, summary_overall.csv, latency_percentiles.csv"
          + (", summary_energy.csv" if erows else "") + ", latency_cdf.png)")


if __name__ == "__main__":
    main()
