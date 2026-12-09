#!/usr/bin/env python3
"""災害避難シナリオ(避難所の情報共有)の結果を集計する。

  python3 experiments/summarize_evac.py [結果ディレクトリ(既定 experiments/results/evac)]

使うレポート (default_settings_Evac.txt で出力):
  *_CreatedMessagesReport.txt    メッセージの作成時刻
  *_DeliveredMessagesReport.txt  到達した時刻・遅延(deliveryTime)・ホップ数
  *_MessageStatsReport.txt       全体の配送率・オーバーヘッド比など
  *_EnergyLevelReport.txt        電池残量(600秒おき)

メッセージの種類 (ID の先頭文字。crowd/evac_crowd.py の write_events):
  R  経路・避難所の様子 (避難所に着いた人 -> まだ着いていない人)。遠くの人へ届けるので、手法の差が出やすい
  S  避難所内の安否・情報共有 (避難所にいる人 -> 避難所にいる人)。混雑・オーバーヘッド・電池の負荷が主

出力:
  1. 種類(R/S/全体) x 時間帯ごとの 配送率 / 5分・10分以内到達率 / 平均・中央値の遅延 / 作成数
  2. 全体のオーバーヘッド比・ホップ数 (ONE の MessageStatsReport。種類や時間帯別は出せない)
  3. 遅延の分布(パーセンタイル表 + CDF図)  ※シードをまとめた分布
  4. 電池残量: 主要な時刻ごとの 平均 / 下位10% / 閾値未満の割合 / 電池切れの割合
  CSV: summary_by_phase.csv, summary_overall.csv, latency_percentiles.csv, summary_energy.csv, 図: latency_cdf.png
時間帯は「メッセージを作成した時刻」で決める(発災からの経過時間)。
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
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "results", "evac")

END = 21600
RATION = [9000, 16200]
metas = sorted(glob.glob(os.path.join(HERE, "..", "crowd", "out", "evac_meta_seed*.json")))
if metas:
    m = json.load(open(metas[0]))
    END, RATION = int(m["end_time"]), m["ration_times"]
H = 3600
# 時間帯: 避難の最盛期 / 配給の前後 / 滞留。配給は 開始〜30分 を「配給」とみなす
PHASES = [("0-1h 避難開始", 0, H), ("1-2.5h 避難の最盛期", H, RATION[0]),
          ("配給1(2.5h〜)", RATION[0], RATION[0] + 1800), ("3-4.5h 滞留", RATION[0] + 1800, RATION[1]),
          ("配給2(4.5h〜)", RATION[1], RATION[1] + 1800), ("5h-終了 滞留", RATION[1] + 1800, END + 1),
          ("全体", 0, END + 1)]
TYPES = [("R", "R 経路・避難所の様子(未到着の人へ)"), ("S", "S 避難所内の安否・情報共有"), ("全", "R+S 全体")]
SNAP_TIMES = [("1h", H), ("2.5h", RATION[0]), ("4h", 4 * H), ("5h", 5 * H), ("終了", END)]
WITHIN = (300, 600)      # 「N秒以内に届いた」の基準 [秒]

THRESH = 1000.0
try:
    txt = open(os.path.join(HERE, "..", "default_settings_Evac.txt"), encoding="utf-8").read()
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
    for tk, _ in TYPES:
        for name, t0, t1 in PHASES:
            ids = [i for i, t in created.items() if t0 <= t < t1 and (tk == "全" or i.startswith(tk))]
            n = len(ids)
            dl = [delivered[i] for i in ids if i in delivered]
            lat = [d[1] for d in dl]
            frac = lambda c: c / n if n else float("nan")
            out[(tk, name)] = dict(
                created=n, delivered=len(dl), prob=frac(len(dl)),
                lat_avg=statistics.mean(lat) if lat else float("nan"),
                lat_med=statistics.median(lat) if lat else float("nan"),
                hop_avg=statistics.mean(d[2] for d in dl) if dl else float("nan"),
                **{f"w{w}": frac(sum(1 for d in dl if d[1] <= w)) for w in WITHIN})
            lats[(tk, name)] = lat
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
    out, ts = {}, sorted(snaps)
    for label, t in SNAP_TIMES:
        tn = min(ts, key=lambda x: abs(x - t))
        v = snaps[tn]
        if not v:
            continue
        out[label] = dict(t=tn, mean=statistics.mean(v), p10=pct(v, 0.10), min=min(v), std=statistics.pstdev(v),
                          below=sum(x < THRESH for x in v) / len(v), dead=sum(x <= 0 for x in v) / len(v))
    return out


def ms(vals, nd=3):
    vals = [v for v in vals if v == v]
    if not vals:
        return "-"
    s = f"{statistics.mean(vals):.{nd}f}"
    return s + (f"±{statistics.stdev(vals):.{nd}f}" if len(vals) > 1 else "")


def table(title, rows, routers, width=24):
    print(f"\n== {title} ==")
    print(f"{'':<22}" + "".join(f"{r:>{width}}" for r in routers))
    for label, cells in rows:
        print(f"{label:<20}" + "".join(f"{c:>{width}}" for c in cells))


def main():
    runs = defaultdict(dict)
    pooled = defaultdict(lambda: defaultdict(list))
    overall, energy = defaultdict(dict), defaultdict(dict)
    for cpath in sorted(glob.glob(os.path.join(ROOT, "*", "seed*", "*_CreatedMessagesReport.txt"))):
        router = cpath.split(os.sep)[-3]
        seed = re.search(r"seed(\d+)", cpath.split(os.sep)[-2]).group(1)
        base = cpath.replace("_CreatedMessagesReport.txt", "")
        dpath, mpath, epath = base + "_DeliveredMessagesReport.txt", base + "_MessageStatsReport.txt", base + "_EnergyLevelReport.txt"
        if not (os.path.exists(dpath) and os.path.exists(mpath)):
            continue
        mstat = read_msgstats(mpath)
        if "created" not in mstat or mstat.get("sim_time", 0) < END - 1:
            print(f"(skip 未完了: {router} seed{seed})")
            continue
        runs[router][seed], lats = run_stats(cpath, dpath)
        for k, l in lats.items():
            pooled[router][k] += l
        overall[router][seed] = mstat
        if os.path.exists(epath):
            energy[router][seed] = energy_stats(read_energy(epath))
    if not runs:
        print("完了した実行が見つかりません:", ROOT)
        return
    routers = sorted(runs)
    print("手法ごとのシード数:", {r: len(runs[r]) for r in routers})

    # ---- 1. 種類 x 時間帯別
    for tk, tlabel in TYPES:
        print(f"\n######## {tlabel} ########")
        for key, label, nd in [("prob", "配送率 (到達数/作成数)", 3),
                               (f"w{WITHIN[0]}", f"{WITHIN[0] // 60}分以内到達率", 3),
                               (f"w{WITHIN[1]}", f"{WITHIN[1] // 60}分以内到達率", 3),
                               ("lat_avg", "平均遅延 [秒]", 1), ("lat_med", "遅延の中央値 [秒]", 1),
                               ("created", "作成メッセージ数", 0)]:
            table(label + "  (シード平均±標準偏差)",
                  [(n, [ms([runs[r][s][(tk, n)][key] for s in runs[r]], nd) for r in routers]) for n, _, _ in PHASES],
                  routers)

    # ---- 2. 全体(ONEのMessageStatsReport)
    ov_keys = [("delivery_prob", "配送率", 3), ("overhead_ratio", "オーバーヘッド比", 1),
               ("latency_avg", "平均遅延[秒]", 1), ("hopcount_avg", "平均ホップ数", 2),
               ("dropped", "破棄(dropped)", 0), ("aborted", "中断(aborted)", 0)]
    table("全体 (ONE の MessageStatsReport。種類・時間帯別は出せない)",
          [(lab, [ms([overall[r][s].get(k, float("nan")) for s in overall[r]], nd) for r in routers]) for k, lab, nd in ov_keys],
          routers)

    # ---- 3. 遅延の分布
    qs = [0.10, 0.25, 0.50, 0.75, 0.90, 0.95]
    show = [("R", "全体"), ("S", "全体"), ("全", "全体")]
    print("\n== 遅延の分布 [秒] (全シードをまとめたパーセンタイル。到達したメッセージのみ) ==")
    prow = []
    for tk, ph in show:
        print(f"  [{tk} / {ph}]")
        print(f"  {'':<22}" + "".join(f"{'p' + str(int(q * 100)):>9}" for q in qs) + f"{'件数':>8}")
        for r in routers:
            v = pooled[r][(tk, ph)]
            row = [pct(v, q) for q in qs]
            print(f"  {r:<22}" + "".join(f"{x:9.1f}" for x in row) + f"{len(v):8d}")
            prow.append([r, tk, ph, len(v)] + row)
    with open(os.path.join(ROOT, "latency_percentiles.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["router", "type", "phase", "n_delivered"] + [f"p{int(q * 100)}" for q in qs])
        w.writerows(prow)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axs = plt.subplots(1, 2, figsize=(10, 4.2))
        for ax, (tk, ttl) in zip(axs, [("R", "R: route/shelter info (to people not yet arrived)"), ("S", "S: safety/info sharing at shelter")]):
            for r in routers:
                v = sorted(pooled[r][(tk, "全体")])
                if v:
                    ax.step(v, [(i + 1) / len(v) for i in range(len(v))], where="post", label=r)
            ax.set_xlabel("latency [s]"); ax.set_ylabel("CDF (of delivered)"); ax.grid(alpha=0.3); ax.set_title(ttl, fontsize=9)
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
        for key, label, nd in [("mean", "残量の平均", 0), ("p10", "残量の下位10%", 0),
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
        print("  ※避難を始める前(自宅にいる間)も電池を消費する(発災時から全員がアプリを使う前提)")

    # ---- CSV
    with open(os.path.join(ROOT, "summary_by_phase.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["router", "seed", "type", "phase", "created", "delivered", "delivery_prob",
                    f"within_{WITHIN[0]}s", f"within_{WITHIN[1]}s", "latency_avg", "latency_med", "hopcount_avg"])
        for r in routers:
            for s in sorted(runs[r]):
                for (tk, n), x in runs[r][s].items():
                    w.writerow([r, s, tk, n, x["created"], x["delivered"], x["prob"],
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
