#!/usr/bin/env python3
"""
災害避難シナリオ: 発災後、周辺の住宅地から京都産業大学(総合体育館を中心とする避難所)へ歩いて集まる人の動きを再現し、
ONE 用の軌跡と、避難所の情報共有(口コミ)の発信イベントを出力する。

  * 避難者 evacuees 人の全員を歩かせる(避難所の入口・配給の行列の混雑を本物に近づけるため)
  * そのうち app_ratio の割合の人だけを「ONE のノード」(=災害用アプリ/Bluetoothを使う人)として軌跡に出す
  * 発災(t=0)時点で、ONE のノードは自宅の位置にいる。避難を始めるまで自宅で待つ(電池は消費する)
  * 歩き方は二段構え(理由は evac_venue.py の冒頭):
      街なか      : 道路網の最短経路を、その人の速さで自由歩行(混雑なし)
      避難所の周り: JuPedSim(群集シミュレータ)。入口の混雑・配給の行列・トイレの往復を再現

  crowd/.venv/bin/python crowd/evac_crowd.py --evacuees 2000 --app-ratio 0.15 --seed 1

行動の仮定(出典未確認。論文では根拠を付けるか感度分析にする):
  * 避難開始: 発災から 4分 + 対数正規(中央値25分, σ=0.7)、最大2時間。世帯(1〜4人)でまとまって歩く
  * 歩く速さ: 正規(平均1.0m/s, σ0.25)を 0.5〜1.5 に収める。世帯は一番遅い人に合わせる
  * 避難所での居場所: 体育館の中 60% / 外(体育館の周りの空き地) 40%、1人2m2
  * 配給: 発災2.5時間後と4.5時間後に、その時いる人の85%が配給所に並ぶ(待ち 2〜8分)
  * トイレ: 1人あたり平均 0.5回/時間(待ち 1〜3分)
  * 一時帰宅: 10%の人が、避難所に着いて30分以上たってから自宅へ戻り(20〜50分滞在)、また避難所へ戻る
    (往復とも自由歩行。避難所の中の部分は居場所と出口を結ぶ直線で、混雑は無視する)
  * メッセージ(口コミ): write_events を参照
"""
import argparse
import json
import math
import random
from pathlib import Path

import numpy as np

import evac_venue
import stadium_crowd as sc

END_TIME = 21600            # 発災から6時間 [秒]
RATION_TIMES = [9000, 16200]  # 配給の時刻: 発災2.5時間後, 4.5時間後
RATION_JOIN = 0.85          # 配給に並ぶ割合
WC_RATE = 0.5 / 3600        # トイレに行く頻度 [回/秒]
HOME_TRIP_PROB = 0.10       # 一時帰宅する人の割合
S_RATE = 1 / 1800           # 避難所内の情報共有を発信する頻度 [通/秒/人] (30分に1通)


# ---------------------------------------------------------------- 自由歩行(解析)
def walk_track(pts, t0, speed):
    """折れ線 pts (k,2) を速さ speed で歩く人の1秒ごとの位置 [(t, x, y)]。最後の点にちょうど着く時刻も入れる。"""
    seg = np.hypot(*np.diff(pts, axis=0).T)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    dur = cum[-1] / speed
    ts = np.arange(math.ceil(t0), t0 + dur, 1.0)
    s = (ts - t0) * speed
    xs, ys = np.interp(s, cum, pts[:, 0]), np.interp(s, cum, pts[:, 1])
    out = [(float(t), float(x), float(y)) for t, x, y in zip(ts, xs, ys)]
    out.append((t0 + dur, float(pts[-1, 0]), float(pts[-1, 1])))
    return out, dur


# ---------------------------------------------------------------- 行動計画
def make_groups(venue, n, rng):
    """避難者nを世帯(1〜4人)にまとめ、自宅・避難開始時刻・居場所を割り当てる。"""
    homes = venue.homes
    weights = [h["area"] for h in homes]
    ind_free = np.ones(len(venue.indoor_cells), dtype=bool)
    out_free = np.ones(len(venue.outdoor_cells), dtype=bool)
    ind_xy = np.array(venue.indoor_cells)
    out_xy = np.array(venue.outdoor_cells)
    assert n <= ind_free.size + out_free.size, "避難所に入りきらない"

    def take(k):
        use_in = rng.random() < evac_venue.INDOOR_SHARE and ind_free.sum() >= k
        if not use_in and out_free.sum() < k:
            use_in = True
        free, xy = (ind_free, ind_xy) if use_in else (out_free, out_xy)
        idx = np.nonzero(free)[0]
        c0 = xy[idx[rng.randrange(len(idx))]]
        d = np.hypot(xy[idx, 0] - c0[0], xy[idx, 1] - c0[1])
        pick = idx[np.argsort(d)[:k]]
        free[pick] = False
        return [tuple(xy[i]) for i in pick], "indoor" if use_in else "outdoor"

    people, gid, left = [], 0, n
    while left > 0:
        size = min(left, rng.choices([1, 2, 3, 4], [0.25, 0.35, 0.25, 0.15])[0])
        left -= size
        home = rng.choices(homes, weights)[0]
        t_leave = min(7200.0, 240.0 + rng.lognormvariate(math.log(1500), 0.7))
        speeds = [min(1.5, max(0.5, rng.gauss(1.0, 0.25))) for _ in range(size)]
        spots, zone = take(size)
        for j in range(size):
            people.append(dict(pid=len(people), gid=gid, home=tuple(home["route"][0]), route=home["route"],
                               t_leave=t_leave + rng.uniform(0, 20), speed=min(speeds) + rng.uniform(-0.05, 0.05),
                               spot=spots[j], zone=zone))
        gid += 1
    for p in people:
        p["t_entry"] = p["t_leave"] + float(np.sum(np.hypot(*np.diff(p["route"], axis=0).T))) / p["speed"]
        p["entry"] = tuple(p["route"][-1])
    return people


def specs_arrival(people):
    """JuPedSim の担当は、避難所の周りに入った所(出口の節点)から居場所まで。"""
    return [dict(pid=p["pid"], t0=p["t_entry"], speed=p["speed"], legs=[(p["spot"], 1.5, 0)], start=p["entry"])
            for p in people]


def free_slot(busy, t0, dur, gap=1200.0):
    return all(t0 + dur + gap <= b0 or t0 >= b1 + gap for b0, b1 in busy)


def make_stay(venue, people, t_arr, rng):
    """避難所に着いたあとの動き(配給・トイレ・一時帰宅)。1人あたりの予定は、前後に20分以上あけて重ならないようにする。
    返り値: specs (JuPedSim。キーは pid*1000+k), events{pid: [(開始, 終了の見込み, 種別)]}, tracks{pid: [一時帰宅の軌跡]}"""
    specs, events, tracks = [], {p["pid"]: [] for p in people}, {}

    def add(p, t0, dur, kind, legs=None):
        events[p["pid"]].append((t0, t0 + dur, kind))
        if legs:
            specs.append(dict(pid=p["pid"] * 1000 + len(events[p["pid"]]), t0=t0, speed=p["speed"], legs=legs,
                              start=p["spot"]))

    for p in people:
        busy, ta = [], t_arr[p["pid"]]
        # 一時帰宅: 居場所 -> 出口 -> (道路網) -> 自宅 -> 滞在 -> 同じ道を戻る -> 居場所。すべて自由歩行
        # (配給より先に決める。そうしないと、配給の前後20分が空かず、10%に届かない)
        if rng.random() < HOME_TRIP_PROB:
            out_path = np.vstack([[p["spot"]], p["route"][::-1]])        # 居場所 -> 出口 -> ... -> 自宅
            _, d_out = walk_track(out_path, 0, p["speed"])
            stay = rng.uniform(1200, 3000)
            dur = 2 * d_out + stay
            lo, hi = ta + 1800, END_TIME - dur - 600
            if hi > lo:
                t0 = rng.uniform(lo, hi)
                go, d1 = walk_track(out_path, t0, p["speed"])
                back, d2 = walk_track(out_path[::-1], t0 + d1 + stay, p["speed"])
                tracks.setdefault(p["pid"], []).extend([go, back])
                add(p, t0, dur, "home")
                busy.append((t0, t0 + dur))
        # 配給(固定の時刻。その時に避難所にいる人だけ)
        for tr in RATION_TIMES:
            if ta + 120 < tr and rng.random() < RATION_JOIN:
                t0 = tr + rng.uniform(0, 600)
                wait = rng.uniform(120, 480)
                dur = wait + 240
                if free_slot(busy, t0, dur):
                    r = rng.choice(venue.ration)
                    jit = (r[0] + rng.uniform(-2, 2), r[1] + rng.uniform(-2, 2))
                    add(p, t0, dur, "ration", [(jit, 3.0, wait), (p["spot"], 1.5, 0)])
                    busy.append((t0, t0 + dur))
        # トイレ(ポアソン。到着10分後から終了10分前まで)
        t = ta + 600
        while True:
            t += rng.expovariate(WC_RATE)
            if t > END_TIME - 600:
                break
            dur = 300.0
            if free_slot(busy, t, dur):
                w = rng.choice(venue.wc)
                jit = (w[0] + rng.uniform(-2, 2), w[1] + rng.uniform(-2, 2))
                dwell = rng.uniform(60, 180)
                add(p, t, dur, "wc", [(jit, 2.5, dwell), (p["spot"], 1.5, 0)])
                busy.append((t, t + dur))
    return specs, events, tracks


def stitch_evac(nodes, people, ph_arr, ph_stay, home_tracks, T):
    """ONE ノードの1秒ごとの位置 pos[i] (T+1, 2)。出発前は自宅、あとは 自由歩行 -> JuPedSim -> ... を並べる。
    最後の位置のまま残る(避難所から出ていかない)。"""
    stay_by_pid = {}
    for key, tr in ph_stay.items():
        stay_by_pid.setdefault(key // 1000, []).append(tr)
    pos = np.zeros((len(nodes), T + 1, 2))
    for i, pid in enumerate(nodes):
        p = people[pid]
        walk_in, _ = walk_track(p["route"], p["t_leave"], p["speed"])
        segs = [walk_in, ph_arr[pid]] + stay_by_pid.get(pid, []) + home_tracks.get(pid, [])
        segs = [s for s in segs if s]
        segs.sort(key=lambda s: s[0][0])
        cur, t_cur = p["home"], 0
        for seg in segs:
            t0 = min(int(seg[0][0]), T)
            if t0 < t_cur:                       # 前の区間とわずかに重なったら、前の終わりから続ける
                t0 = t_cur
            pos[i, t_cur:t0] = cur
            last_t = t0
            pos[i, t0] = (seg[0][1], seg[0][2])
            for (t, x, y) in seg:
                t = min(int(t), T)
                if t < last_t:
                    continue
                pos[i, last_t:t + 1] = pos[i, last_t]
                pos[i, t] = (x, y)
                last_t = t
            cur, t_cur = (pos[i, last_t, 0], pos[i, last_t, 1]), last_t + 1
        pos[i, min(t_cur, T):] = cur
    return np.round(pos, 2)


def write_events(path, nodes, people, t_arr, events, r_fanout, s_fanout, rng):
    """ONE の外部イベント形式: 時刻 C メッセージID 発信 宛先 サイズ。

    R(経路・避難所の様子): 避難所に着いて1分後の人が、まだ着いていない人(自宅にいる人・移動中の人)r_fanout人へ送る。
       「この道は通れない」「体育館は満員、校庭へ」のような内容を想定。サイズ 20〜100KB(文章+小さい写真)。
    S(避難所内の安否・情報共有): 避難所にいる人が平均30分に1通、その時刻に避難所にいる他の人 s_fanout人へ送る。
       サイズ 1〜5KB(文章のみ)。一時帰宅中の人は「いない」ものとして扱う。
    """
    idx = {pid: i for i, pid in enumerate(nodes)}
    away = {pid: [(a, b) for a, b, k in events[pid] if k == "home"] for pid in nodes}

    def on_site(pid, t):
        if t < t_arr[pid]:
            return False
        return not any(a <= t <= b for a, b in away[pid])

    lines = []
    for pid in nodes:                                       # R
        t = t_arr[pid] + 60
        if t >= END_TIME:
            continue
        pend = [q for q in nodes if q != pid and t_arr[q] > t]
        if not pend:
            continue
        for dst in rng.sample(pend, min(r_fanout, len(pend))):
            lines.append((t, "R", idx[pid], idx[dst], rng.randrange(20, 101) * 1000))
    for pid in nodes:                                       # S
        t = t_arr[pid] + 120
        while True:
            t += rng.expovariate(S_RATE)
            if t >= END_TIME - 60:
                break
            if not on_site(pid, t):
                continue
            here = [q for q in nodes if q != pid and on_site(q, t)]
            if not here:
                continue
            for dst in rng.sample(here, min(s_fanout, len(here))):
                lines.append((t, "S", idx[pid], idx[dst], rng.randrange(1, 6) * 1000))
    lines.sort(key=lambda x: x[0])
    cnt = {"R": 0, "S": 0}
    with open(path, "w") as f:
        f.write("# time C msgId from to size  (R: route/shelter info to people not yet arrived, S: safety/info sharing at the shelter)\n")
        for k, (t, kind, s, d, size) in enumerate(lines):
            f.write(f"{t:.1f} C {kind}{k} {s} {d} {size}\n")
            cnt[kind] += 1
    return cnt


def snapshot(venue, pos, path, times):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axs = plt.subplots(2, len(times), figsize=(4.6 * len(times), 9))
    for k, (label, t) in enumerate(times):
        p = pos[:, t]
        for row, (lim, ax) in enumerate(zip([1300, 90], axs[:, k])):
            ax.fill(*venue.geom.exterior.xy, color="0.9")
            for b in venue.buildings:
                ax.fill(*b.exterior.xy, color="0.7", lw=0)
            ax.plot(*venue.gym.exterior.xy, "r-", lw=0.8)
            ax.scatter(p[:, 0], p[:, 1], s=6 if row == 0 else 14, c="tab:red", zorder=3)
            ax.set_xlim(-lim, lim); ax.set_ylim(-lim, lim); ax.set_aspect("equal")
            ax.set_xticks([]); ax.set_yticks([])
            if row == 0:
                ax.set_title(label)
    fig.tight_layout()
    fig.savefig(path, dpi=60)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--evacuees", type=int, default=2000)
    ap.add_argument("--app-ratio", type=float, default=0.15)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--r-fanout", type=int, default=3, help="R(経路・避難所の様子)を何人に送るか")
    ap.add_argument("--s-fanout", type=int, default=2, help="S(安否・情報共有)を何人に送るか")
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)

    venue = evac_venue.build()
    s = venue.stats
    print(f"避難者 {a.evacuees}人 / 出発地の建物 {s['homes']} / 経路長 5/50/95%={s['route_len_m']}m / "
          f"避難所 体育館内 {s['indoor_cells']}席 外 {s['outdoor_cells']}席")
    people = make_groups(venue, a.evacuees, rng)
    print(f"世帯 {people[-1]['gid'] + 1} / 体育館内 {sum(p['zone'] == 'indoor' for p in people)}人")

    print("歩行シミュレーション(避難所の周りだけ JuPedSim):")
    ph_arr = sc.run_phase("避難所へ入る", specs_arrival(people), 0, END_TIME - 1, venue.region, rng, dt=0.05)
    t_arr = {p["pid"]: ph_arr[p["pid"]][-1][0] for p in people}
    specs, events, tracks = make_stay(venue, people, t_arr, rng)
    kinds = {k: sum(1 for ev in events.values() for e in ev if e[2] == k) for k in ("ration", "wc", "home")}
    print(f"  避難所での予定: {kinds}")
    t_first = min(sp["t0"] for sp in specs) - 30
    ph_stay = sc.run_phase("避難所内", specs, max(0, t_first), END_TIME - 1, venue.region, rng, dt=0.05)

    n_one = round(a.evacuees * a.app_ratio)
    nodes = sorted(rng.sample(range(a.evacuees), n_one))
    pos = stitch_evac(nodes, people, ph_arr, ph_stay, {pid: tracks[pid] for pid in nodes if pid in tracks}, END_TIME)

    cnt = write_events(out / f"evac_events_seed{a.seed}.txt", nodes, people, t_arr, events, a.r_fanout, a.s_fanout, rng)
    shift = (-float(pos[..., 0].min()) + 10.0, -float(pos[..., 1].min()) + 10.0)
    max_x, max_y, nlines = sc.write_trace(pos, out / f"evac_trace_seed{a.seed}.txt", shift)
    arr = sorted(t_arr[p] for p in nodes)
    meta = dict(venue="Kyoto Sangyo University (Sogo Taiikukan) shelter", seed=a.seed, evacuees=a.evacuees, app_ratio=a.app_ratio,
                n_one_nodes=n_one, end_time=END_TIME, ration_times=RATION_TIMES, shift=shift,
                world_size=[max_x, max_y], trace_lines=nlines, messages=cnt, schedule=kinds,
                arrival_quartiles=[arr[len(arr) // 4], arr[len(arr) // 2], arr[3 * len(arr) // 4]],
                one_node_to_person=nodes)
    (out / f"evac_meta_seed{a.seed}.json").write_text(json.dumps(meta, indent=1))
    proj = Path(__file__).resolve().parent.parent
    rel = lambda name: str((out / name).resolve().relative_to(proj)) if (out / name).resolve().is_relative_to(proj) \
        else str(out / name)
    (out / f"evac_settings_seed{a.seed}.txt").write_text(
        f"# crowd/evac_crowd.py が自動生成 (seed={a.seed}, 避難者{a.evacuees}人, ONEノード{n_one}人)\n"
        f"MovementModel.rngSeed = {a.seed}\n"
        f"Scenario.endTime = {END_TIME}\n"
        f"Group1.nrofHosts = {n_one}\n"
        f"MovementModel.worldSize = {int(max_x)}, {int(max_y)}\n"
        f"ExternalMovement.file = {rel(f'evac_trace_seed{a.seed}.txt')}\n"
        f"Events1.filePath = {rel(f'evac_events_seed{a.seed}.txt')}\n")
    with open(out / f"evac_presence_seed{a.seed}.csv", "w") as f:
        f.write("node,person,t_leave,t_arrive\n")
        for i, pid in enumerate(nodes):
            f.write(f"{i},{pid},{people[pid]['t_leave']:.0f},{t_arr[pid]:.0f}\n")
    snapshot(venue, pos, out / f"evac_snapshots_seed{a.seed}.png",
             [("t=10min", 600), ("t=30min", 1800), ("t=1h", 3600), ("t=2.5h (ration)", 9300), ("t=5h", 18000)])
    print(f"設定: {out}/evac_settings_seed{a.seed}.txt")
    print(f"出力: evac_trace_seed{a.seed}.txt ({nlines}行) ONEノード={n_one} world={max_x:g}x{max_y:g} 口コミ={cnt}")
    print(f"到着時刻(ONEノード) 25/50/75%: {[round(x / 60) for x in meta['arrival_quartiles']]}分")


if __name__ == "__main__":
    main()
