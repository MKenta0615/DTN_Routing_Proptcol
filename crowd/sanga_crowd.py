#!/usr/bin/env python3
"""
サンガスタジアム by KYOCERA の試合日を JuPedSim で再現し、ONE 用の軌跡を出力する。

  * 来場者 attendance 人の全員を JuPedSim で歩かせる(通路・ゲート・出入口の混雑を本物に近づけるため)
  * そのうち app_ratio の割合の人だけを「ONE のノード」(=アプリ/Bluetoothを使う人)として軌跡に出す
    -> 全員をONEに入れると、スタンド内の約300人が互いに通信範囲に入り計算が破綻するため。
       app_ratio は「普及率」というパラメータとして感度分析できる。

  crowd/.venv/bin/python crowd/sanga_crowd.py --attendance 8000 --app-ratio 0.1 --seed 1

行動の仮定(出典未確認のもの。論文では根拠を付けるか感度分析にする):
  来場手段 駅60% / 駐車場30% / 徒歩・送迎10%、駅利用者は15分間隔の電車の到着に合わせて到着、
  ゲート通過はキックオフの中央値35分前(3〜95分)、2〜4人のグループで行動、
  ハーフタイムに45%が席を立つ、試合後は8%が早退・60%がすぐ退場・32%が混雑を避けて遅れて退場。
"""
import argparse
import json
import math
import random
from pathlib import Path

import numpy as np

import sanga_venue
import stadium_crowd as sc
from sanga_venue import gate_prob

TRAIN_PERIOD = 900     # 電車の到着間隔 [秒] (仮定)


def nearest(pts, ref, k=3, rng=None):
    pts = sorted(pts, key=lambda p: math.hypot(p[0] - ref[0], p[1] - ref[1]))[:k]
    return rng.choice(pts)


def sample_in(region, rng):
    minx, miny, maxx, maxy = region.bounds
    from shapely.geometry import Point
    for _ in range(200):
        p = Point(rng.uniform(minx, maxx), rng.uniform(miny, maxy))
        if region.contains(p):
            return (p.x, p.y)
    c = region.representative_point()
    return (c.x, c.y)


def make_people(v, attendance, rng):
    # 席の割り当て用: 各列の使用済みフラグ
    used = [[False] * len(r) for r in v.rows]
    cand_rows = [i for i, r in enumerate(v.rows) if len(r) > 4]
    weights = [len(v.rows[i]) for i in cand_rows]
    n_seats = sum(len(r) for r in v.rows)
    assert attendance <= n_seats * 0.9, f"席が足りない: {attendance}人 > {n_seats}席の9割"

    def take(k):
        """隣り合うk席を探す。見つからなければ1席ずつ空席を探す。"""
        for _ in range(400):
            ri = rng.choices(cand_rows, weights)[0]
            row = v.rows[ri]
            if len(row) < k:
                continue
            s0 = rng.randrange(0, len(row) - k + 1)
            if not any(used[ri][s0:s0 + k]):
                for j in range(k):
                    used[ri][s0 + j] = True
                return [row[s0 + j] for j in range(k)]
        out = []
        for _ in range(k):
            while True:
                ri = rng.choices(cand_rows, weights)[0]
                j = rng.randrange(len(v.rows[ri]))
                if not used[ri][j]:
                    used[ri][j] = True
                    out.append(v.rows[ri][j])
                    break
        return out

    shares = [s["share"] for s in v.sources]
    people, gid, left = [], 0, attendance
    while left > 0:
        size = min(left, rng.choices([1, 2, 3, 4], [0.2, 0.4, 0.2, 0.2])[0])
        left -= size
        src = rng.choices(range(len(v.sources)), shares)[0]
        anchor = v.sources[src]["anchor"]
        gate = rng.choices(range(len(v.gates)), gate_prob(v, anchor))[0]
        before = min(95.0, max(3.0, rng.lognormvariate(math.log(35), 0.55)))
        t_gate = sc.KICKOFF - before * 60                     # ゲートを通る時刻
        speed = lambda: min(1.8, max(0.8, rng.gauss(1.3, 0.2)))
        g_out = v.gates[gate]["out"]
        walk = math.hypot(g_out[0] - anchor[0], g_out[1] - anchor[1]) * 1.3 / 1.2
        t_spawn = t_gate - walk
        if v.sources[src]["name"] == "station":              # 電車の到着に合わせて固まって来る
            slot = math.floor((t_spawn - 30) / TRAIN_PERIOD) * TRAIN_PERIOD
            t_spawn = max(0.0, slot) + rng.uniform(30, 150)
        t_spawn = max(0.0, t_spawn)
        u = rng.random()
        detour = ("shop", rng.uniform(120, 420)) if u < 0.35 else \
                 ("wc", rng.uniform(60, 180)) if u < 0.50 else None
        ht = None
        if rng.random() < 0.45:
            ht = (rng.choice(["wc", "shop"]), rng.uniform(60, 300),
                  sc.FIRST_HALF_END - 90 + rng.expovariate(1 / 150))
        u = rng.random()
        if u < 0.08:
            t_exit = sc.FULL_TIME - rng.uniform(120, 600)
        elif u < 0.68:
            t_exit = sc.FULL_TIME + 30 + rng.expovariate(1 / 240)
        else:
            t_exit = sc.FULL_TIME + rng.uniform(480, 1800)
        seats = take(size)
        start = sample_in(v.sources[src]["region"], rng)
        for seat in seats:
            people.append(dict(pid=len(people), gid=gid, seat=seat, src=src, gate=gate,
                               t_spawn=t_spawn + rng.uniform(0, 6), detour=detour, ht=ht,
                               t_exit=t_exit + rng.uniform(0, 6), speed=speed(),
                               start=start))
        gid += 1
    return people


def near_vom(v, seat):
    return min(v.vomitories, key=lambda p: math.hypot(p[0] - seat[0], p[1] - seat[1]))


def poi(v, kind, ref, rng):
    x, y = nearest(v.wc if kind == "wc" else v.shops, ref, 3, rng)
    return (x + rng.uniform(-1.5, 1.5), y + rng.uniform(-1.5, 1.5))


def specs_arrival(v, people, rng):
    out = []
    for p in people:
        g = v.gates[p["gate"]]
        vom = near_vom(v, p["seat"])
        legs = [(g["out"], 3.0, 0), (g["inn"], 1.5, 0)]
        if p["detour"]:
            legs.append((poi(v, p["detour"][0], g["inn"], rng), 1.5, p["detour"][1], p["detour"][0]))
        legs += [(vom, 2.5, 0), (p["seat"], 0.7, 0)]
        out.append(dict(pid=p["pid"], t0=p["t_spawn"], speed=p["speed"], legs=legs, start=p["start"]))
    return out


def specs_halftime(v, people, rng):
    out = []
    for p in people:
        if not p["ht"]:
            continue
        kind, dwell, t0 = p["ht"]
        vom = near_vom(v, p["seat"])
        legs = [(vom, 2.5, 0), (poi(v, kind, vom, rng), 1.5, dwell, kind), (vom, 2.5, 0), (p["seat"], 0.7, 0)]
        out.append(dict(pid=p["pid"], t0=t0 + rng.uniform(0, 6), speed=p["speed"], legs=legs, start=p["seat"]))
    return out


def specs_exit(v, people, rng):
    out = []
    for p in people:
        g = v.gates[p["gate"]]
        vom = near_vom(v, p["seat"])
        sink = v.sources[p["src"]]["anchor"]
        legs = [(vom, 2.5, 0), (g["inn"], 1.5, 0), (g["out"], 3.0, 0), (sink, 8.0, 0)]
        out.append(dict(pid=p["pid"], t0=p["t_exit"], speed=p["speed"], legs=legs, start=p["seat"]))
    return out


def write_reviews(path, remap, presence, fanout, rng):
    """ONE の外部イベント形式: 時刻 C メッセージID 発信 宛先 サイズ。
    発信 = 売店での滞在を終えたノード。宛先 = その時刻に会場内にいる他のノードからランダムにfanout人。"""
    visits = sorted((t, remap[pid]) for pid, t, kind in sc.VISIT_LOG if kind == "shop" and pid in remap)
    nodes = sorted(presence)
    lines, k = [], 0
    for t, src in visits:
        here = [n for n in nodes if n != src and presence[n][0] <= t <= presence[n][1]]
        if not here:
            continue
        for dst in rng.sample(here, min(fanout, len(here))):
            lines.append(f"{t} C R{k} {src} {dst} {rng.randrange(100, 501) * 1000}")
            k += 1
    with open(path, "w") as f:
        f.write("# time C msgId from to size  (stall review: sent when a fan leaves a stall)\n")
        f.write("\n".join(lines) + "\n")
    return len(visits)


def snapshot(v, pos, node_pids, path, times):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axs = plt.subplots(2, 2, figsize=(14, 12))
    for ax, (label, t) in zip(axs.ravel(), times):
        ax.fill(*v.geom.exterior.xy, color="0.92")
        ax.plot(*v.footprint.exterior.xy, "r-", lw=0.8)
        ax.plot(*v.pitch.exterior.xy, "g-", lw=0.8)
        p = pos[:, t]
        on = p[:, 0] > -330
        ax.scatter(p[on, 0], p[on, 1], s=4, c="tab:red")
        ax.set_title(f"{label}  ONE nodes on site: {int(on.sum())}", fontsize=10)
        ax.set_xlim(-330, 340); ax.set_ylim(-180, 340); ax.set_aspect("equal")
    fig.tight_layout()
    fig.savefig(path, dpi=70)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--attendance", type=int, default=8000)
    ap.add_argument("--app-ratio", type=float, default=0.10)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--review-fanout", type=int, default=3, help="1件の口コミを何人に送るか")
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)

    v = sanga_venue.build()
    n_seats = sum(len(r) for r in v.rows)
    people = make_people(v, a.attendance, rng)
    print(f"来場 {a.attendance}人 / 座席候補 {n_seats} / グループ {people[-1]['gid'] + 1} / 出発地 {len(v.sources)}")

    print("歩行シミュレーション:")
    sc.VISIT_LOG.clear()
    ph_arr = sc.run_phase("arrival", specs_arrival(v, people, rng), 0, sc.FIRST_HALF_END - 60, v.geom, rng)
    ph_ht = sc.run_phase("halftime", specs_halftime(v, people, rng), sc.FIRST_HALF_END - 150,
                         sc.HT_END + 600, v.geom, rng)
    ph_ex = sc.run_phase("exit", specs_exit(v, people, rng), sc.FULL_TIME - 700, sc.END_TIME - 1, v.geom, rng)

    # ONE のノード = 来場者のうち app_ratio の割合(ランダム)
    n_one = round(a.attendance * a.app_ratio)
    node_pids = sorted(rng.sample(range(a.attendance), n_one))
    remap = {pid: i for i, pid in enumerate(node_pids)}
    phases = [{remap[pid]: tr for pid, tr in ph.items() if pid in remap} for ph in (ph_arr, ph_ht, ph_ex)]

    # 会場外の待機グリッド: 作業範囲の西側に置く(通信範囲10mより離す)
    cols = 30
    off = [(-360.0 - 12.0 * (i % cols), -170.0 + 12.0 * (i // cols)) for i in range(n_one)]
    pos, presence = sc.stitch(n_one, phases, sc.END_TIME, off=off)

    # 売店の口コミ: 売店での滞在を終えた人(ONEノード)が、その時刻に会場内にいる他のノードへ送る
    n_rev = write_reviews(out / f"sanga_reviews_seed{a.seed}.txt", remap, presence, a.review_fanout, rng)
    shift = (-float(pos[..., 0].min()) + 10.0, -float(pos[..., 1].min()) + 10.0)
    max_x, max_y, nlines = sc.write_trace(pos, out / f"sanga_trace_seed{a.seed}.txt", shift)
    srv = v.gates[0]["inn"]
    meta = dict(venue="Sanga Stadium by KYOCERA", seed=a.seed, attendance=a.attendance, app_ratio=a.app_ratio,
                n_one_nodes=n_one, end_time=sc.END_TIME, kickoff=sc.KICKOFF,
                first_half_end=sc.FIRST_HALF_END, second_half_start=sc.HT_END, full_time=sc.FULL_TIME,
                shift=shift, world_size=[max_x, max_y], trace_lines=nlines, shop_visits_by_one_nodes=n_rev, review_fanout=a.review_fanout,
                server_in_one=[round(srv[0] + shift[0], 1), round(srv[1] + shift[1], 1)],
                one_node_to_person=node_pids)
    (out / f"sanga_meta_seed{a.seed}.json").write_text(json.dumps(meta, indent=1))
    # ONE にそのまま渡せる上書き設定(いつもの java ... default_settings_Sanga.txt <これ> の形で使う)
    proj = Path(__file__).resolve().parent.parent
    rel = lambda name: str((out / name).resolve().relative_to(proj)) if (out / name).resolve().is_relative_to(proj) \
        else str(out / name)
    (out / f"sanga_settings_seed{a.seed}.txt").write_text(
        f"# crowd/sanga_crowd.py が自動生成 (seed={a.seed}, 来場{a.attendance}人, ONEノード{n_one}人)\n"
        f"MovementModel.rngSeed = {a.seed}\n"
        f"Scenario.endTime = {sc.END_TIME}\n"
        f"Group1.nrofHosts = {n_one}\n"
        f"MovementModel.worldSize = {int(max_x)}, {int(max_y)}\n"
        f"ExternalMovement.file = {rel(f'sanga_trace_seed{a.seed}.txt')}\n"
        f"Events1.filePath = {rel(f'sanga_reviews_seed{a.seed}.txt')}\n")
    with open(out / f"sanga_presence_seed{a.seed}.csv", "w") as f:
        f.write("node,on_site_from,on_site_to\n")
        for i, (t0, t1) in sorted(presence.items()):
            f.write(f"{i},{t0},{t1}\n")
    snapshot(v, pos, node_pids, out / f"sanga_snapshots_seed{a.seed}.png",
             [("arrival K-20min", sc.KICKOFF - 1200), ("halftime +2.5min", sc.FIRST_HALF_END + 150),
              ("full time +3min", sc.FULL_TIME + 180), ("full time +12min", sc.FULL_TIME + 720)])
    print(f"設定: {out}/sanga_settings_seed{a.seed}.txt")
    print(f"出力: sanga_trace_seed{a.seed}.txt ({nlines}行) ONEノード={n_one} world={max_x:g}x{max_y:g} server={meta['server_in_one']}")


if __name__ == "__main__":
    main()
